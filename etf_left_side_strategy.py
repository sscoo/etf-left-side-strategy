import pandas as pd
import akshare as ak

def etf_left_side_strategy(symbol="sh880482", threshold=0.10):
    """
    开发一个中国A股ETF的左侧策略：
    统计指定ETF每个区间的涨幅和跌幅。
    从局部最低到局部最高算一次上涨，涨幅要求 >= threshold。
    从局部最高到局部最低算一次下跌，跌幅要求 >= threshold。
    小幅度的反弹或回调（< threshold）忽略，继续计算当前趋势。
    """
    print(f"正在尝试获取 {symbol} 历史数据...")
    try:
        # 使用akshare获取新浪财经ETF历史数据
        df = ak.fund_etf_hist_sina(symbol=symbol)
    except Exception as e:
        print(f"带前缀获取失败，尝试去前缀获取: {e}")
        try:
            pure_symbol = symbol.replace("sh", "").replace("sz", "")
            df = ak.fund_etf_hist_sina(symbol=pure_symbol)
        except Exception as e2:
            print(f"数据获取最终失败: {e2}")
            return None

    if df is None or df.empty:
        print("警告: 未获取到数据。请检查网络或者股票代码是否有效。")
        return None

    # 新浪数据返回通常包含 date, open, high, low, close, volume 等
    # 按照日期排序
    df['date'] = pd.to_datetime(df['date'])
    df = df.sort_values('date').reset_index(drop=True)

    # get high and low prices to use for peak and trough values respectively
    # while close price can be optionally tracked, using high and low makes more sense
    prices_high = df['high'].values
    prices_low = df['low'].values
    dates = df['date'].dt.strftime('%Y-%m-%d').values

    if len(dates) == 0:
        return None

    direction = 0  # 0: 趋势未知, 1: 上涨(UP), -1: 下跌(DOWN)
    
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
            # 在没有有效趋势前，同时追踪最高和最低点
            if current_high >= last_trough_val * (1 + threshold):
                # 确认上涨趋势
                direction = 1
                last_peak_val = current_high
                last_peak_date = current_date
            elif current_low <= last_peak_val * (1 - threshold):
                # 确认下跌趋势
                direction = -1
                last_trough_val = current_low
                last_trough_date = current_date
            else:
                # 还没到幅度，不断更新目前的最高最低
                if current_high > last_peak_val:
                    last_peak_val = current_high
                    last_peak_date = current_date
                if current_low < last_trough_val:
                    last_trough_val = current_low
                    last_trough_date = current_date
                    
        elif direction == 1:
            # 当前处于上涨趋势中
            if current_high > last_peak_val:
                # 创出新高，局部最高点更新
                last_peak_val = current_high
                last_peak_date = current_date
            elif current_low <= last_peak_val * (1 - threshold):
                # 从局部最高点回撤超过了阈值，说明上涨趋势结束并转为下跌
                # 记录这波上涨
                results.append({
                    '类型': '上涨',
                    '起始日期': last_trough_date,
                    '结束日期': last_peak_date,
                    '起始价格': last_trough_val,
                    '结束价格': last_peak_val,
                    '振幅变化': (last_peak_val - last_trough_val) / last_trough_val
                })
                # 状态转为下跌，当前点就是新的局部最低点（起步）
                direction = -1
                last_trough_val = current_low
                last_trough_date = current_date
                
        elif direction == -1:
            # 当前处于下跌趋势中
            if current_low < last_trough_val:
                # 创出新低，局部最低点更新
                last_trough_val = current_low
                last_trough_date = current_date
            elif current_high >= last_trough_val * (1 + threshold):
                # 从局部最低点反弹超过了阈值，说明下跌趋势结束并转为上涨
                # 记录这波下跌
                results.append({
                    '类型': '下跌',
                    '起始日期': last_peak_date,
                    '结束日期': last_trough_date,
                    '起始价格': last_peak_val,
                    '结束价格': last_trough_val,
                    '振幅变化': (last_trough_val - last_peak_val) / last_peak_val
                })
                # 状态转为上涨，当前点就是新的局部最高点（起步）
                direction = 1
                last_peak_val = current_high
                last_peak_date = current_date

    # 可以把最后未完成的有效趋势加上，标识为(进行中)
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
    return results_df, df

if __name__ == "__main__":
    # 以房地产ETF为例，如 sh512200（华夏中证全指房地产ETF）
    target_etf = "sh880482"
    target_threshold = 0.10  # 10%
    
    print(f"============== A股左侧ETF策略统计 ({target_etf}) ==============\n")
    res = etf_left_side_strategy(target_etf, threshold=target_threshold)
    
    if res is not None:
        stats_df, raw_df = res
        print(f"数据获取成功！总获取天数: {len(raw_df)} 天 (从 {raw_df['date'].dt.date.iloc[0]} 到 {raw_df['date'].dt.date.iloc[-1]})\n")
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
            output_CSV = f"left_side_strategy_{target_etf}.csv"
            stats_df.to_csv(output_CSV, index=False, encoding='utf-8-sig')
            print(f"\n结果已经输出至 {output_CSV}")
