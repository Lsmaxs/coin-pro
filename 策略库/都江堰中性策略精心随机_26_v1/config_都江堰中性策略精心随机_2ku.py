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
    'hour_offset': '30m',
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
    'name': 'FixedRatioStrategy',
    'hold_period': '1H',
    'params': {
        'cap_ratios': [0.5, 0.5],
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
                    ('VolumeMaxBias_进出场阈值分离', (612, 0.1, 0.8, '2026-02-01'), 'val:==1'),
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
                "offset_list": [0, 1],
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
            } for x in [681, 1096]
        ],
    ),
]

leverage = 1
black_list = []
white_list = []
