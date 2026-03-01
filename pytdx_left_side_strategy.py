import pandas as pd
from pytdx.hq import TdxHq_API
import time

def fetch_tdx_data(symbol, market_guess=None):
    """
    通过 pytdx 获取指定股票/指数的历史日线数据。
    为了获取更长周期数据，会翻页抓取。
    """
    api = TdxHq_API()
    
    # 常用有效免费服务器列表
    servers = [
        # ('sztdx.gtjas.com', 7709),
        # ('shtdx.gtjas.com', 7709),
        # ('jstdx.gtjas.com', 7709),
        ('127.71.187.122', 7709),
        ('115.238.90.165', 7709),
        ('180.153.18.170', 7709),
        ('218.75.126.9', 7709),
        ('60.12.136.250', 7709),
        ('60.191.117.167', 7709)
    ]

    connected = False
    for ip, port in servers:
        print(f"尝试连接 pytdx 服务器: {ip}:{port}...")
        try:
            if api.connect(ip, port):
                connected = True
                print("连接成功！")
                break
        except Exception:
            pass

    if not connected:
        print("无法连接到任何通达信服务器，请检查网络。")
        return None

    # 由于通达信板块指数（88开头）大部分在市场1（上交所代码体系内），我们首先尝试市场1
    # 日线类别为 9
    category = 9 
    
    markets_to_try = [1, 0] if market_guess is None else [market_guess]
    
    all_data = []
    found_market = -1
    
    for market in markets_to_try:
        # 首先获取一小段看看是否成功
        test_bars = api.get_index_bars(category, market, symbol, 0, 1)
        if test_bars and len(test_bars) > 0:
            found_market = market
            break
            
    if found_market == -1:
        print(f"在市场 0 和 1 均未找到代码 {symbol} 的数据。")
        api.disconnect()
        return None
        
    print(f"确认代码 {symbol} 在市场 {found_market}，开始获取全量历史数据...")
    
    page = 0
    while True:
        # 每次最多获取 800 条
        bars = api.get_index_bars(category, found_market, symbol, page * 800, 800)
        if not bars:
            break
        all_data.extend(bars)
        page += 1
        if len(bars) < 800:
            break
            
    api.disconnect()
    
    if not all_data:
        return None

    df = pd.DataFrame(all_data)
    # 通达信返回的时间通常是 'datetime' 字段如 '2023-01-01 15:00'
    # 有时含有分栏信息，需要将其转化为标准 datetime 并去重排序
    df['date'] = pd.to_datetime(df['datetime'].apply(lambda x: str(x)[0:10]), errors='coerce')
    
    # 去除无效的时间行
    df = df.dropna(subset=['date'])
    
    # 去重并排序，因为 pytdx 的历史倒序获取可能产生重叠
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
    target_symbol = "880482"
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
