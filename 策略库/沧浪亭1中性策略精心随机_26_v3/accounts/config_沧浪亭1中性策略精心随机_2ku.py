"""
邢不行｜策略分享会
仓位管理实盘框架

版权所有 ©️ 邢不行
微信: xbx1717

本代码仅供个人学习使用，未经授权不得复制、修改或用于商业用途。

Author: 邢不行
"""
# ====================================================================================================
# ** 实盘账户配置 **
# ‼️‼️‼️账户配置，需要在accounts下的文件中做配置 ‼️‼️‼️
# 此处只是展示配置的结构，具体配置情参考 accounts 文件夹下的 _55mBTC样例.py
# ====================================================================================================
account_config = {
    # ++++ 分钟偏移功能 ++++
    # 支持任意时间开始的小时级别K线
    'hour_offset': '15m',
}  # 实盘账户配置，需要在accounts下的文件中做配置，此处只是结构上的展示

# ====================================================================================================
# ** 策略细节配置 **
# ‼️‼️‼️需要在accounts下的文件中做配置‼️‼️‼️
# 此处只是展示配置的结构，具体配置情参考 accounts 文件夹下的 _55mBTC样例.py
# ====================================================================================================
strategy_name = '随机策略'
get_kline_num = 5000
min_kline_num = 0

strategy_config = {
    'name': 'DriftExposureLeverageStrategy_v2',
    'hold_period': '1H',
    'params': {
        # 初始策略权重分配
        # 注：每个子策略需为单方向的纯多、纯空策略
        # 按照strategy_pool中dict的顺序，依次对应权重和多空方向
        'cap_ratios': [0.5, 0.5],
        'direction_list': ['long', 'short'],

        # 初始化建仓时间（含该时刻）
        # 主要用于配置实盘初始资金分配时间，以便和回测保持一致
        # 要求：实盘初始时间 > 所有子策略回测的起始时间
        # 回测中保持start_date即可，实盘可指定具体时间，如：2026-03-01 12:20:00，并搭配对应的仓位比例cap_ratios
        # 初始时间和仓位比例从本地回测的data/子策略回测结果目录下的仓位比例-原始.csv中获取
        'init_time': '2021-01-01 00:00:00',

        # =========================
        # 敞口约束（常规）
        # =========================
        # 是否启用常规净敞口约束
        # 敞口 = (多头仓位 - 空头仓位) / 账户净值
        'exposure_limit_enabled': True,
        # 默认配置表示：最多允许偏空 10%（空头可比多头多 0.1）
        'exposure_limit_min': -0.1,
        # 默认配置表示：最多允许偏多 30%
        'exposure_limit_max': 0.3,

        # =========================
        # 二次敞口约束（低杠杆收紧）
        # =========================
        # 是否启用“低杠杆场景下的更严格敞口控制”
        'exposure_by_lev_enabled': True,
        # 触发阈值：当总杠杆 < 1.0 时触发
        # 触发后会额外应用更严格的敞口限制
        'exposure_by_lev_threshold': 1.0,
        # 默认配置表示：低杠杆下，敞口必须为0（即保持多空中性）
        'exposure_by_lev_min': -0.0,
        'exposure_by_lev_max': 0.0,

        # =========================
        # 总杠杆约束
        # =========================
        # 是否启用总杠杆上下限控制
        # 杠杆 = (多头仓位 + 空头仓位) / 账户净值
        'leverage_limit_enabled': True,
        # 默认配置表示：总杠杆不低于1x，不超过1.8x
        'leverage_limit_min': 1.0,
        'leverage_limit_max': 1.8,

        # =========================
        # 极端波动不做Rebalance
        # =========================
        # n小时内空头净值涨跌幅超过阈值，则在接下来的m小时内不做Rebalance
        # 默认开启，默认参数分别为1、0.1、4
        'short_freeze_enabled': True,
        # 触发检测窗口，单位小时
        # 表示用最近 n 小时的空头侧组合净值变化来判断是否触发
        'short_freeze_window_hours': 1,
        # 触发阈值
        # 例如 0.10 表示窗口内涨跌幅绝对值超过 10% 时触发
        'short_freeze_threshold': 0.10,
        # 冻结持续时长，单位小时
        # 触发后从当前时刻起连续冻结 m 小时
        'short_freeze_duration_hours': 4,
    }
}

strategy_pool = [
    dict(
        name='多头组合',
        strategy_list=[
            {
                "strategy": "Strategy_都江堰",
                "offset_list": [0],
                "hold_period": "1H",
                "market": "mix_swap",
                'cap_weight': 0.3,
                'long_cap_weight': 1,
                'short_cap_weight': 0,
                'long_select_coin_num': 999,
                'short_select_coin_num': 0,
                "factor_list": [
                    ('QuoteVolumeMean', True, 24, 1),
                ],
                "filter_list": [
                    ('VolumeMaxBias_进出场阈值分离', (1381, 0.1, 0.7, '2026-02-01'), 'val:==1'),
                ],
                "use_custom_func": False,
            },
            {
                "strategy": "Strategy_做多BTC",
                "offset_list": [0],
                "hold_period": "1H",
                "market": "spot_spot",
                'cap_weight': 0.2 / 4,
                'long_cap_weight': 1,
                'short_cap_weight': 0,
                'long_select_coin_num': 999,
                'short_select_coin_num': 0,
                "factor_list": [
                    ('SelectCoin', True, 'BTC-USDT', 1),
                ],
                "use_custom_func": False,
            },
            {
                "strategy": "Strategy_做多ETH",
                "offset_list": [0],
                "hold_period": "1H",
                "market": "spot_spot",
                'cap_weight': 0.2 / 4,
                'long_cap_weight': 1,
                'short_cap_weight': 0,
                'long_select_coin_num': 999,
                'short_select_coin_num': 0,
                "factor_list": [
                    ('SelectCoin', True, 'ETH-USDT', 1),
                ],
                "use_custom_func": False,
            },
            {
                "strategy": "Strategy_做多SOL",
                "offset_list": [0],
                "hold_period": "1H",
                "market": "spot_spot",
                'cap_weight': 0.2 / 4,
                'long_cap_weight': 1,
                'short_cap_weight': 0,
                'long_select_coin_num': 999,
                'short_select_coin_num': 0,
                "factor_list": [
                    ('SelectCoin', True, 'SOL-USDT', 1),
                ],
                "use_custom_func": False,
            },
            {
                "strategy": "Strategy_做多BNB",
                "offset_list": [0],
                "hold_period": "1H",
                "market": "swap_swap",
                'cap_weight': 0.2 / 4,
                'long_cap_weight': 1,
                'short_cap_weight': 0,
                'long_select_coin_num': 999,
                'short_select_coin_num': 0,
                "factor_list": [
                    ('SelectCoin', True, 'BNB-USDT', 1),
                ],
                "use_custom_func": False,
            },
        ],
    ),
    dict(
        name='落单狗',
        strategy_list=[
            {
                "strategy": "Strategy_落单狗",
                "offset_list": [9, 20],
                "hold_period": "24H",
                "market": "swap_swap",
                "cap_weight": 1,
                "long_cap_weight": 0,
                "short_cap_weight": 1,
                "long_select_coin_num": 0,
                "short_select_coin_num": 0.5,
                "factor_list": [
                    ('VolumeRatio', False, x, 1),
                ],
                "filter_list": [
                    ('HoursSinceSpotAndSwap', 1, 'val:>0'),
                    ('CorrBTC', x, 'pct:<0.1'),
                ],
                "use_custom_func": False,
            } for x in [350, 742]
        ],
    ),
]

leverage = 1
black_list = []
white_list = []
