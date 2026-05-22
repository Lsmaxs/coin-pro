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
# ====================================================================================================
account_config = {'hour_offset': '25m'}  # 实盘账户配置

# ====================================================================================================
# ** 策略细节配置 **
# ‼️‼️‼️需要在accounts下的文件中做配置‼️‼️‼️
# ====================================================================================================
strategy_name = '魔改_沧浪亭1中性策略精心随机_2ku回测版'  # 当前账户运行策略的名称。可以自己任意取
min_kline_num = '0'  # 最少上市多久，不满该K线根数的币剔除，即剔除刚刚上市的新币。168：标识168个小时，即：7*24
get_kline_num = 1000  # 获取多少根K线。这里跟策略日频和小时频影响。日线策略，代表多少根日线k。小时策略，代表多少根小时k
strategy_config = {
    'name': 'DriftExposureLeverageStrategy_v2',  # *必填。使用什么策略
    'hold_period': '1H',  # *必填。聚合后策略持仓周期
    'params': {
        'direction_list': ['long', 'short'],
        'cap_ratios': [0.7659962470975855, 0.8176339514172158],
        'init_time': '2025-01-01 22:00:00',
        'exposure_limit_enabled': True,
        'exposure_limit_min': -0.1,
        'exposure_limit_max': 0.3,
        'exposure_by_lev_enabled': True,
        'exposure_by_lev_threshold': 1,
        'exposure_by_lev_min': 0,
        'exposure_by_lev_max': 0,
        'leverage_limit_enabled': True,
        'leverage_limit_min': 1,
        'leverage_limit_max': 1.8,
        'short_freeze_enabled': True,
        'short_freeze_window_hours': 1,
        'short_freeze_threshold': 0.1,
        'short_freeze_duration_hours': 4,
    },
}  # 策略配置
strategy_pool = [
    dict(
        name='多头组合',
        strategy_list=[
            {
                "strategy": "Strategy_都江堰",
                "offset_list": [0],
                "hold_period": "1H",
                "market": "mix_swap",
                "cap_weight": 0.3,
                "long_cap_weight": 1,
                "short_cap_weight": 0,
                "long_select_coin_num": 999,
                "filter_list": [('VolumeMaxBias_进出场阈值分离', [1381, 0.1, 0.7, '2025-01-01'], 'val:==1')],
                "factor_list": [('QuoteVolumeMean', True, 24, 1)],
                "use_custom_func": False,
            },
            {
                "strategy": "Strategy_做多BTC",
                "offset_list": [0],
                "hold_period": "1H",
                "market": "spot_spot",
                "cap_weight": 0.05,
                "long_cap_weight": 1,
                "short_cap_weight": 0,
                "long_select_coin_num": 999,
                "factor_list": [('SelectCoin', True, 'BTC-USDT', 1)],
                "use_custom_func": False,
            },
            {
                "strategy": "Strategy_做多ETH",
                "offset_list": [0],
                "hold_period": "1H",
                "market": "spot_spot",
                "cap_weight": 0.05,
                "long_cap_weight": 1,
                "short_cap_weight": 0,
                "long_select_coin_num": 999,
                "factor_list": [('SelectCoin', True, 'ETH-USDT', 1)],
                "use_custom_func": False,
            },
            {
                "strategy": "Strategy_做多SOL",
                "offset_list": [0],
                "hold_period": "1H",
                "market": "spot_spot",
                "cap_weight": 0.05,
                "long_cap_weight": 1,
                "short_cap_weight": 0,
                "long_select_coin_num": 999,
                "factor_list": [('SelectCoin', True, 'SOL-USDT', 1)],
                "use_custom_func": False,
            },
            {
                "strategy": "Strategy_做多BNB",
                "offset_list": [0],
                "hold_period": "1H",
                "market": "swap_swap",
                "cap_weight": 0.05,
                "long_cap_weight": 1,
                "short_cap_weight": 0,
                "long_select_coin_num": 999,
                "factor_list": [('SelectCoin', True, 'BNB-USDT', 1)],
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
                "short_select_coin_num": 0.5,
                "filter_list": [('HoursSinceSpotAndSwap', 1, 'val:>0'), ('CorrBTC', 350, 'pct:<0.1')],
                "factor_list": [('VolumeRatio', False, 350, 1)],
                "use_custom_func": False,
            },
            {
                "strategy": "Strategy_落单狗",
                "offset_list": [9, 20],
                "hold_period": "24H",
                "market": "swap_swap",
                "cap_weight": 1,
                "long_cap_weight": 0,
                "short_cap_weight": 1,
                "short_select_coin_num": 0.5,
                "filter_list": [('HoursSinceSpotAndSwap', 1, 'val:>0'), ('CorrBTC', 742, 'pct:<0.1')],
                "factor_list": [('VolumeRatio', False, 742, 1)],
                "use_custom_func": False,
            },
        ],
    ),
]  # 策略池
leverage = 1  # 杠杆数
black_list = []  # 拉黑名单
white_list = []  # 白名单
# rebalance_mode =  # 换仓模式控制