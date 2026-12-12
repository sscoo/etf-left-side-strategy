"""
A股左侧板块指数策略统计（通达信日线取数，新协议实现）

取数说明
--------
原版本依赖 pytdx 老协议（7709 端口旧握手 + K 线命令 0x010c），该协议已被
通达信服务端拒绝，公共服务器返回空数据。本版本改用通达信 V7.71+ 新协议：
  1. Setup3 客户端标识改为 ASCII "tdxlevel"，请求头需携带递增 seq/b[5]；
  2. K 线命令改为 0x052d，日线类别由旧协议的 9 改为 4；
  3. 指数 K 线记录尾部多 4 字节（涨/跌家数 u16×2），解码时需跳过。
     注意：直接用 tdxdata 等按个股布局解码的客户端取指数会从第二根开始错位，
     本文件已按指数布局处理；`is_index=False` 时按个股布局（不跳 4 字节）。

客户端为本文件内嵌实现（价格/成交量解码沿用 pytdx 的 MIT 实现），
无需安装 pytdx / tdxdata，仅依赖 pandas。

仅用于个人学习与研究，数据版权归通达信及相关交易所所有。
"""
import socket
import struct
import time
import zlib

import pandas as pd

# 新协议主站（connect.cfg [HQHOST] 条目，2026-12 实测可用）
TDX_SERVERS = [
    ("110.41.147.114", 7709),
    ("122.51.120.217", 7709),
    ("150.158.160.2", 7709),
    ("49.232.15.141", 7709),
    ("sztdx.gtjas.com", 7709),
    ("shtdx.gtjas.com", 7709),
    ("jstdx.gtjas.com", 7709),
]

_DAILY_CATEGORY = 4          # 新协议日线类别（pytdx 老协议为 9）
_PAGE_SIZE = 800             # 单次请求最多根数
_MAX_PAGES = 50              # 翻页上限（约 40000 根），防止异常死循环

_SETUP1 = bytes.fromhex("0c0218940001030003000d0001")
_SETUP3 = (b"\x0c\x03\x18\x99\x00\x01\x20\x00\x20\x00\xdb\x0f"
           b"tdxlevel\x00\x00\x00\x52\xb8\xf6\x40\x07"
           + b"\x00" * 13 + b"\x05")


# --------------------------------------------------------------------------
# 解码（沿用 pytdx 实现，MIT License, https://github.com/rainx/pytdx）
# --------------------------------------------------------------------------
def _get_price(data, pos):
    """变长有符号整数：bit7=续读，bit6=符号，低 6 位为首段。"""
    pos_byte = 6
    bdata = data[pos]
    intdata = bdata & 0x3F
    sign = bool(bdata & 0x40)
    if bdata & 0x80:
        while True:
            pos += 1
            bdata = data[pos]
            intdata += (bdata & 0x7F) << pos_byte
            pos_byte += 7
            if not (bdata & 0x80):
                break
    pos += 1
    if sign:
        intdata = -intdata
    return intdata, pos


def _get_volume(ivol):
    """通达信自定义浮点成交量/成交额格式。"""
    logpoint = ivol >> 24
    hleax = (ivol >> 16) & 0xFF
    lheax = (ivol >> 8) & 0xFF
    lleax = ivol & 0xFF

    dw_ecx = logpoint * 2 - 0x7F
    dw_edx = logpoint * 2 - 0x86
    dw_esi = logpoint * 2 - 0x8E
    dw_eax = logpoint * 2 - 0x96

    dbl_xmm6 = pow(2.0, abs(dw_ecx))
    if dw_ecx < 0:
        dbl_xmm6 = 1.0 / dbl_xmm6

    if hleax > 0x80:
        tmp3 = pow(2.0, dw_edx + 1)
        dbl_xmm4 = pow(2.0, dw_edx) * 128.0 + (hleax & 0x7F) * tmp3
    elif dw_edx >= 0:
        dbl_xmm4 = pow(2.0, dw_edx) * hleax
    else:
        dbl_xmm4 = (1 / pow(2.0, -dw_edx)) * hleax

    dbl_xmm3 = pow(2.0, dw_esi) * lheax
    dbl_xmm1 = pow(2.0, dw_eax) * lleax
    if hleax & 0x80:
        dbl_xmm3 *= 2.0
        dbl_xmm1 *= 2.0
    return dbl_xmm6 + dbl_xmm4 + dbl_xmm3 + dbl_xmm1


# --------------------------------------------------------------------------
# 通达信新协议行情客户端（日线）
# --------------------------------------------------------------------------
class _TdxClient:
    """单条连接，可连续发送多个请求；连接中断时自动重连一次。"""

    def __init__(self, timeout=10.0):
        self.timeout = timeout
        self._sock = None
        self._seq = 0x20
        self._b5 = 1
        self.host = None

    def connect(self, servers=TDX_SERVERS):
        last_err = None
        for ip, port in servers:
            print(f"尝试连接服务器: {ip}:{port}...")
            try:
                self._open(ip, port)
                self.host = (ip, port)
                print("连接成功！")
                return True
            except Exception as e:
                last_err = e
                self.close()
        print(f"无法连接到任何通达信服务器（末次错误: {last_err!r}），请检查网络。")
        return False

    def _open(self, ip, port):
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.settimeout(self.timeout)
        self._sock.connect((ip, port))
        self._seq = 0x20
        self._b5 = 1
        # 两步握手：新协议 Setup3 使用 "tdxlevel"
        for pkt in (_SETUP1, _SETUP3):
            self._sock.sendall(pkt)
            hdr, _ = self._recv_frame(timeout=6)
            if hdr is None:
                raise ConnectionError("握手无响应")

    def close(self):
        if self._sock is not None:
            try:
                self._sock.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass
            try:
                self._sock.close()
            except Exception:
                pass
            self._sock = None

    def _recv_frame(self, timeout=None):
        s = self._sock
        to = timeout if timeout is not None else self.timeout
        s.settimeout(to)
        head = b""
        t0 = time.time()
        while len(head) < 16:
            if time.time() - t0 > to:
                return None, None
            try:
                chunk = s.recv(16 - len(head))
            except socket.timeout:
                return None, None
            if not chunk:
                return None, None
            head += chunk

        zipsz, unzipsz = struct.unpack("<HH", head[12:16])
        cmd = struct.unpack("<H", head[10:12])[0]
        body = b""
        while len(body) < zipsz:
            try:
                chunk = s.recv(min(zipsz - len(body), 65536))
            except socket.timeout:
                break
            if not chunk:
                break
            body += chunk

        data = body
        if zipsz != unzipsz and body:
            data = zlib.decompressobj().decompress(body)
        return dict(cmd=cmd, zip=zipsz, unzip=unzipsz), data

    def _request(self, b2, b3, cmd, payload, timeout=10.0, retry=True):
        if self._sock is None:
            raise ConnectionError("未连接")
        n = len(payload) + 2
        pkt = (bytes([0x0C, self._seq & 0xFF, b2, b3, 0x00, self._b5 & 0xFF])
               + struct.pack("<H", n) + struct.pack("<H", n)
               + struct.pack("<H", cmd) + payload)
        try:
            self._sock.sendall(pkt)
        except Exception:
            if not retry:
                raise
            self.close()
            if not self.connect():
                raise ConnectionError("重连失败")
            return self._request(b2, b3, cmd, payload, timeout, retry=False)

        hdr, data = self._recv_frame(timeout)
        if hdr is None:
            if not retry:
                raise ConnectionError(f"请求无响应 (cmd=0x{cmd:04x})")
            self.close()
            if not self.connect():
                raise ConnectionError("重连失败")
            return self._request(b2, b3, cmd, payload, timeout, retry=False)

        self._seq = (self._seq + 1) & 0xFF
        self._b5 = (self._b5 + 1) & 0xFF
        return hdr, data

    def get_bars(self, market, code, start=0, count=800, is_index=True):
        """
        获取日线（新协议 0x052d）。start=0 从最新往回，可分页翻页。

        is_index=True 时按指数布局解码（成交额后多 4 字节涨/跌家数需跳过）；
        个股/ETF 传 False。返回 list[dict]，字段与 pytdx 一致：
        datetime/open/close/high/low/vol/amount。
        """
        pay = (struct.pack("<H", market) + code.encode("ascii")
               + struct.pack("<H", _DAILY_CATEGORY) + struct.pack("<H", 1)
               + struct.pack("<H", start) + struct.pack("<H", count))
        pay += b"\x00" * (43 - len(pay))

        hdr, data = self._request(0x08, 0xD2, 0x052D, pay)
        if hdr["cmd"] != 0x052D or not data or len(data) < 6:
            return []

        (num,) = struct.unpack("<H", data[0:2])
        pos = 2
        bars = []
        pre_diff_base = 0
        for _ in range(num):
            if pos + 4 > len(data):
                break
            (zipday,) = struct.unpack("<I", data[pos:pos + 4])
            pos += 4

            d_open, pos = _get_price(data, pos)
            d_close, pos = _get_price(data, pos)
            d_high, pos = _get_price(data, pos)
            d_low, pos = _get_price(data, pos)

            (vol_raw,) = struct.unpack("<I", data[pos:pos + 4])
            vol = _get_volume(vol_raw)
            pos += 4
            (amt_raw,) = struct.unpack("<I", data[pos:pos + 4])
            amount = _get_volume(amt_raw)
            pos += 4
            if is_index:
                pos += 4  # 指数记录尾部：涨/跌家数 u16×2

            open_p = pre_diff_base + d_open
            close_p = open_p + d_close
            high_p = open_p + d_high
            low_p = open_p + d_low
            pre_diff_base = open_p + d_close

            year, rem = divmod(zipday, 10000)
            month, day = divmod(rem, 100)
            bars.append({
                "datetime": "%d-%02d-%02d 15:00" % (year, month, day),
                "open": open_p / 1000.0,
                "close": close_p / 1000.0,
                "high": high_p / 1000.0,
                "low": low_p / 1000.0,
                "vol": vol,
                "amount": amount,
            })
        return bars


def fetch_tdx_data(symbol, market_guess=None, is_index=True):
    """
    通过通达信新协议获取指定股票/指数的历史日线数据。
    为了获取更长周期数据，会翻页抓取（每页 800 条）。

    symbol: 6 位代码字符串，如 "881026"、"000300"。
    is_index: True=指数/板块指数布局（默认）；个股/ETF 传 False。
    """
    client = _TdxClient()
    if not client.connect():
        return None

    try:
        # 由于通达信板块指数（88开头）大部分在市场1（上交所代码体系内），我们首先尝试市场1
        markets_to_try = [1, 0] if market_guess is None else [market_guess]

        all_data = []
        found_market = -1

        for market in markets_to_try:
            # 首先获取一小段看看是否成功
            test_bars = client.get_bars(market, symbol, 0, 1, is_index=is_index)
            if test_bars and len(test_bars) > 0:
                found_market = market
                break

        if found_market == -1:
            print(f"在市场 0 和 1 均未找到代码 {symbol} 的数据。")
            return None

        print(f"确认代码 {symbol} 在市场 {found_market}，开始获取全量历史数据...")

        page = 0
        while page < _MAX_PAGES:
            # 每次最多获取 800 条
            bars = client.get_bars(found_market, symbol, page * _PAGE_SIZE,
                                   _PAGE_SIZE, is_index=is_index)
            if not bars:
                break
            all_data.extend(bars)
            page += 1
            if len(bars) < _PAGE_SIZE:
                break
    finally:
        client.close()

    if not all_data:
        return None

    df = pd.DataFrame(all_data)
    # 通达信返回的时间通常是 'datetime' 字段如 '2023-01-01 15:00'
    # 有时含有分栏信息，需要将其转化为标准 datetime 并去重排序
    df['date'] = pd.to_datetime(df['datetime'].apply(lambda x: str(x)[0:10]), errors='coerce')

    # 去除无效的时间行
    df = df.dropna(subset=['date'])

    # 去重并排序，因为历史倒序翻页获取可能产生重叠
    df = df.drop_duplicates(subset=['date'])
    df = df.sort_values('date').reset_index(drop=True)
    return df


def left_side_strategy(df, threshold=0.10):
    prices_high = df['high'].values
    prices_low = df['low'].values
    dates = df['date'].dt.strftime('%Y-%m-%d').values

    if len(dates) == 0:
        return None

    direction = 0

    last_peak_val = prices_high[0]
    last_peak_date = dates[0]

    last_trough_val = prices_low[0]
    last_trough_date = dates[0]

    results = []

    for i in range(1, len(dates)):
        current_high = prices_high[i]
        current_low = prices_low[i]
        current_date = dates[i]

        if direction == 0:
            if current_high >= last_trough_val * (1 + threshold):
                direction = 1
                last_peak_val = current_high
                last_peak_date = current_date
            elif current_low <= last_peak_val * (1 - threshold):
                direction = -1
                last_trough_val = current_low
                last_trough_date = current_date
            else:
                if current_high > last_peak_val:
                    last_peak_val = current_high
                    last_peak_date = current_date
                if current_low < last_trough_val:
                    last_trough_val = current_low
                    last_trough_date = current_date

        elif direction == 1:
            if current_high > last_peak_val:
                last_peak_val = current_high
                last_peak_date = current_date
            elif current_low <= last_peak_val * (1 - threshold):
                results.append({
                    '类型': '上涨',
                    '起始日期': last_trough_date,
                    '结束日期': last_peak_date,
                    '起始价格': last_trough_val,
                    '结束价格': last_peak_val,
                    '振幅变化': (last_peak_val - last_trough_val) / last_trough_val
                })
                direction = -1
                last_trough_val = current_low
                last_trough_date = current_date

        elif direction == -1:
            if current_low < last_trough_val:
                last_trough_val = current_low
                last_trough_date = current_date
            elif current_high >= last_trough_val * (1 + threshold):
                results.append({
                    '类型': '下跌',
                    '起始日期': last_peak_date,
                    '结束日期': last_trough_date,
                    '起始价格': last_peak_val,
                    '结束价格': last_trough_val,
                    '振幅变化': (last_trough_val - last_peak_val) / last_peak_val
                })
                direction = 1
                last_peak_val = current_high
                last_peak_date = current_date

    if direction == 1:
        results.append({
            '类型': '上涨 (进行中)',
            '起始日期': last_trough_date,
            '结束日期': last_peak_date,
            '起始价格': last_trough_val,
            '结束价格': last_peak_val,
            '振幅变化': (last_peak_val - last_trough_val) / last_trough_val
        })
    elif direction == -1:
        results.append({
            '类型': '下跌 (进行中)',
            '起始日期': last_peak_date,
            '结束日期': last_trough_date,
            '起始价格': last_peak_val,
            '结束价格': last_trough_val,
            '振幅变化': (last_trough_val - last_peak_val) / last_peak_val
        })

    results_df = pd.DataFrame(results)
    return results_df

if __name__ == "__main__":
    # 以 880482 为例
    target_symbol = "881026"
    target_threshold = 0.10  # 10%

    print(f"============== A股左侧板块指数策略统计 ({target_symbol}) ==============\n")

    # 1. 获取数据
    df = fetch_tdx_data(target_symbol)

    if df is not None and not df.empty:
        # 2. 运行策略
        stats_df = left_side_strategy(df, threshold=target_threshold)

        print(f"\n数据获取成功！总获取天数: {len(df)} 天 (从 {df['date'].dt.date.iloc[0]} 到 {df['date'].dt.date.iloc[-1]})\n")
        print("--- 策略统计结果 (有效涨跌幅 > 10%) ---")

        if stats_df.empty:
            print("未找到符合 >10% 波段的涨跌区间。")
        else:
            # 格式化输出百分比和价格
            stats_df['起始价格'] = stats_df['起始价格'].apply(lambda x: f"{x:.4f}")
            stats_df['结束价格'] = stats_df['结束价格'].apply(lambda x: f"{x:.4f}")
            stats_df['振幅变化'] = stats_df['振幅变化'].apply(lambda x: f"{x*100:.2f}%")

            print(stats_df.to_string(index=False))

            completed_up = stats_df[stats_df['类型'] == '上涨']
            completed_down = stats_df[stats_df['类型'] == '下跌']

            print(f"\n统计:")
            print(f"有效上涨（完成）次数: {len(completed_up)}")
            print(f"有效下跌（完成）次数: {len(completed_down)}")

            # 保存到CSV
            output_CSV = f"left_side_strategy_{target_symbol}.csv"
            stats_df.to_csv(output_CSV, index=False, encoding='utf-8-sig')
            print(f"\n策略计算结果已输出至 {output_CSV}")

    else:
        print("最终获取数据失败，请重试或更换代码。")
