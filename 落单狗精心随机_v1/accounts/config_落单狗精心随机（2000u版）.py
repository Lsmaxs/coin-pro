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
    'hour_offset': '45m',
}  # 实盘账户配置，需要在accounts下的文件中做配置，此处只是结构上的展示

# ====================================================================================================
# ** 策略细节配置 **
# ‼️‼️‼️需要在accounts下的文件中做配置‼️‼️‼️
# 此处只是展示配置的结构，具体配置情参考 accounts 文件夹下的 _55mBTC样例.py
# ====================================================================================================
strategy_name = '随机策略'  # 当前账户运行策略的名称。可以自己任意取
get_kline_num = 1500  # 获取多少根K线。这里跟策略日频和小时频影响。日线策略，代表多少根日线k。小时策略，代表多少根小时k
min_kline_num = 0 # 最小k线数量

strategy_config = {
    'name': 'FixedRatioStrategy',  # *必填。使用什么策略，这里是轮动策略
    'hold_period': '1H',  # *必填。聚合后策略持仓周期。目前回测支持日线级别、小时级别。例：1H，6H，3D，7D......
    'params': {'cap_ratios': [1 / 2] * 2},
}

strategy_pool = [
    dict(
        name='四饼',
        strategy_list=[
            {
                "strategy": "Strategy_做多BTC",
                "offset_list": [0],
                "hold_period": "1H",
                "market": "spot_spot",
                # 资金权重。程序会自动根据这个权重计算你的策略占比，具体可以看1.8的直播讲解
                'cap_weight': 1,
                'long_cap_weight': 1,
                'short_cap_weight': 0,
                'long_select_coin_num': 999,
                'short_select_coin_num': 0,
                # 选币因子信息列表，用于`2_选币_单offset.py`，`3_计算多offset资金曲线.py`共用计算资金曲线
                "factor_list": [
                    ('SelectCoin', True, 'BTC-USDT', 1),
                ],
                "use_custom_func": False  # 使用系统内置因子计算、过滤函数
            }
        ] + [
            {
                "strategy": "Strategy_做多ETH",
                "offset_list": [0],
                "hold_period": "1H",
                "market": "spot_spot",
                # 资金权重。程序会自动根据这个权重计算你的策略占比，具体可以看1.8的直播讲解
                'cap_weight': 1,
                'long_cap_weight': 1,
                'short_cap_weight': 0,
                'long_select_coin_num': 999,
                'short_select_coin_num': 0,
                # 选币因子信息列表，用于`2_选币_单offset.py`，`3_计算多offset资金曲线.py`共用计算资金曲线
                "factor_list": [
                    ('SelectCoin', True, 'ETH-USDT', 1),
                ],
                "use_custom_func": False  # 使用系统内置因子计算、过滤函数
            }
        ] + [
            {
                "strategy": "Strategy_做多SOL",
                "offset_list": [0],
                "hold_period": "1H",
                "market": "spot_spot",
                # 资金权重。程序会自动根据这个权重计算你的策略占比，具体可以看1.8的直播讲解
                'cap_weight': 1,
                'long_cap_weight': 1,
                'short_cap_weight': 0,
                'long_select_coin_num': 999,
                'short_select_coin_num': 0,
                # 选币因子信息列表，用于`2_选币_单offset.py`，`3_计算多offset资金曲线.py`共用计算资金曲线
                "factor_list": [
                    ('SelectCoin', True, 'SOL-USDT', 1),
                ],
                "use_custom_func": False  # 使用系统内置因子计算、过滤函数
            }
        ] + [
            {
                "strategy": "Strategy_做多BNB",
                "offset_list": [0],
                "hold_period": "1H",
                "market": "swap_swap",
                # 资金权重。程序会自动根据这个权重计算你的策略占比，具体可以看1.8的直播讲解
                'cap_weight': 1,
                'long_cap_weight': 1,
                'short_cap_weight': 0,
                'long_select_coin_num': 999,
                'short_select_coin_num': 0,
                # 选币因子信息列表，用于`2_选币_单offset.py`，`3_计算多offset资金曲线.py`共用计算资金曲线
                "factor_list": [
                    ('SelectCoin', True, 'BNB-USDT', 1),
                ],
                "use_custom_func": False  # 使用系统内置因子计算、过滤函数
            }
        ],
    ),
    dict(
        name='落单狗',
        strategy_list=[
            {
                "strategy": "Strategy_落单狗",
                "offset_list": [1, 5, 9, 19],
                "hold_period": "24H",
                "market": "swap_swap",
                "cap_weight": 1,
                "long_cap_weight": 0,
                "short_cap_weight": 1,
                "long_select_coin_num": 999,
                "short_select_coin_num": 0.5,
                "factor_list": [
                    ('VolumeRatio', False, x, 1),
                ],
                "filter_list": [
                    ('HoursSinceSpotAndSwap', 1, 'val:>0'),
                    ('CorrBTC', x, 'pct:<0.1'),
                ],
                "use_custom_func": False,
            }
            for x in [424, 545, 750, 1090]
        ],
    ),
]  # 策略池
leverage = 1  # 杠杆数。我看哪个赌狗要把这里改成大于1的。高杠杆如梦幻泡影。不要想着一夜暴富，脚踏实地赚自己该赚的钱。
black_list = []  # 拉黑名单，永远不会交易。不喜欢的币、异常的币。例：LUNA-USDT, 这里与实盘不太一样，需要有'-'
white_list = []  # 如果不为空，即只交易这些币，只在这些币当中进行选币。例：LUNA-USDT, 这里与实盘不太一样，需要有'-'

