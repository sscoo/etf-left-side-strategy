import pandas as pd

def calculate_statistics(csv_file):
    df = pd.read_csv(csv_file)
    
    # 将振幅变化从百分比字符串转换为浮点数
    df['振幅变化_float'] = df['振幅变化'].str.rstrip('%').astype(float) / 100.0
    
    # 区分上涨和下跌 (忽略进行中的，或者包括进行中的取决于类型列的具体值。之前的类型是 '上涨', '下跌', '上涨 (进行中)', '下跌 (进行中)')
    up_df = df[df['类型'].str.contains('上涨')]
    down_df = df[df['类型'].str.contains('下跌')]
    
    total_up = len(up_df)
    total_down = len(down_df)
    
    print(f"==========================================")
    print(f"===              上涨统计              ===")
    print(f"==========================================")
    print(f"历史上上涨的总次数: {total_up}")
    if total_up > 0:
        print("【累计概率】")
        for threshold in [0.1, 0.2, 0.3, 0.4, 0.5]:
            count = len(up_df[up_df['振幅变化_float'] >= threshold])
            prob = count / total_up
            print(f"涨幅 >= {threshold*100:2.0f}% 的次数: {count:3} 占总上涨的概率: {prob*100:6.2f}%")
            
        print("\n【区间概率】")
        intervals_up = [(0.1, 0.2), (0.2, 0.3), (0.3, 0.4), (0.4, 0.5)]
        for low, high in intervals_up:
            count = len(up_df[(up_df['振幅变化_float'] >= low) & (up_df['振幅变化_float'] < high)])
            prob = count / total_up
            print(f"涨幅 {low*100:2.0f}% - {high*100:2.0f}% 的次数: {count:3} 占总上涨的概率: {prob*100:6.2f}%")
            
        count_above_50 = len(up_df[up_df['振幅变化_float'] >= 0.5])
        prob_above_50 = count_above_50 / total_up
        print(f"涨幅 >= 50%    的次数: {count_above_50:3} 占总上涨的概率: {prob_above_50*100:6.2f}%")
        
    print(f"\n==========================================")
    print(f"===              下跌统计              ===")
    print(f"==========================================")
    print(f"历史上下跌的总次数: {total_down}")
    if total_down > 0:
        print("【累计概率】")
        for threshold in [-0.1, -0.2, -0.3, -0.4, -0.5]:
            count = len(down_df[down_df['振幅变化_float'] <= threshold])
            prob = count / total_down
            print(f"跌幅 >= {-threshold*100:2.0f}% 的次数: {count:3} 占总下跌的概率: {prob*100:6.2f}%")
            
        print("\n【区间概率】")
        intervals_down = [(-0.1, -0.2), (-0.2, -0.3), (-0.3, -0.4), (-0.4, -0.5)]
        for high, low in intervals_down:
            count = len(down_df[(down_df['振幅变化_float'] <= high) & (down_df['振幅变化_float'] > low)])
            prob = count / total_down
            print(f"跌幅 {-high*100:2.0f}% - {-low*100:2.0f}% 的次数: {count:3} 占总下跌的概率: {prob*100:6.2f}%")
            
        count_below_50 = len(down_df[down_df['振幅变化_float'] <= -0.5])
        prob_below_50 = count_below_50 / total_down
        print(f"跌幅 >= 50%    的次数: {count_below_50:3} 占总下跌的概率: {prob_below_50*100:6.2f}%")

if __name__ == "__main__":
    target_csv = "left_side_strategy_881026.csv"
    try:
        calculate_statistics(target_csv)
    except FileNotFoundError:
        print(f"未找到文件 {target_csv}，请先运行策略脚本生成数据。")
