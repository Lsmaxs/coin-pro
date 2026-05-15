# -*- coding: utf-8 -*-
"""
这个是我自己整理使用的，路径类工具，可以实现：
- 获取基于某一个地址的绝对路径: get_folder_by_root
- 获取相对于文件夹的

回测网页版 | 邢不行 | 2025分享会
author: 邢不行
微信: xbx6660
"""

import os
import shutil
from pathlib import Path

from config import fuel_data_path
from utils.constant import is_debug

# 通过当前文件的位置，获取项目根目录
PROJECT_ROOT = os.path.abspath(os.path.join(__file__, os.path.pardir, os.path.pardir))


# ====================================================================================================
# ** 功能函数 **
# - get_folder_by_root: 获取基于某一个地址的绝对路径
# - get_folder_path: 获取相对于项目根目录的，文件夹的绝对路径
# - get_file_path: 获取相对于项目根目录的，文件的绝对路径
# ====================================================================================================
def get_folder_by_root(root, *paths, auto_create=True) -> str:
    """
    获取基于某一个地址的绝对路径
    :param root: 相对的地址，默认为运行脚本同目录
    :param paths: 路径
    :param auto_create: 是否自动创建需要的文件夹们
    :return: 绝对路径
    """
    _full_path = os.path.join(root, *paths)
    if auto_create and (not os.path.exists(_full_path)):  # 判断文件夹是否存在
        try:
            os.makedirs(_full_path)  # 不存在则创建
        except FileExistsError:
            pass  # 并行过程中，可能造成冲突
    return str(_full_path)


def get_folder_path(*paths, auto_create=True, as_path_type=True) -> str | Path:
    """
    获取相对于项目根目录的，文件夹的绝对路径
    :param paths: 文件夹路径
    :param auto_create: 是否自动创建
    :param as_path_type: 是否返回Path对象
    :return: 文件夹绝对路径
    """
    _p = get_folder_by_root(PROJECT_ROOT, *paths, auto_create=auto_create)
    if as_path_type:
        return Path(_p)
    return _p


def get_file_path(*paths, auto_create=True, as_path_type=True) -> str | Path:
    """
    获取相对于项目根目录的，文件的绝对路径
    :param paths: 文件路径
    :param auto_create: 是否自动创建
    :param as_path_type: 是否返回Path对象
    :return: 文件绝对路径
    """
    parent = get_folder_path(*paths[:-1], auto_create=auto_create, as_path_type=True)
    _p = parent / paths[-1]
    if as_path_type:
        return _p
    return str(_p)


def get_backtest_folder_path(*paths, auto_create=True, as_path_type=True) -> str | Path:
    backtest_root = os.path.abspath(os.path.join(__file__, os.path.pardir, os.path.pardir, os.path.pardir))
    return get_folder_path(backtest_root, *paths, auto_create=auto_create, as_path_type=as_path_type)


def get_backtest_file_path(*paths, auto_create=True, as_path_type=True) -> str | Path:
    backtest_root = os.path.abspath(os.path.join(__file__, os.path.pardir, os.path.pardir, os.path.pardir))
    return get_file_path(backtest_root, *paths, auto_create=auto_create, as_path_type=as_path_type)


def get_cfg_root_path(as_path_type=True) -> str | Path:
    """
    获取 config 分组根目录路径: data/cfg/
    :param as_path_type: 是否返回Path对象
    :return: cfg 根目录路径
    """
    return get_folder_path('data', 'cfg', as_path_type=as_path_type)


def migrate_legacy_configs():
    """
    启动时自动迁移：将 data/ 下的遗留配置文件移动到 data/cfg/。
    - 仅处理 data/ 第一层的 .py 文件
    - 跳过 config.py（活跃配置，位置特殊）
    - 跳过以 _ 或 . 开头的文件
    - 目标已存在同名文件时跳过，不覆盖
    """
    data_dir = get_folder_path('data', as_path_type=True)
    cfg_dir = get_cfg_root_path(as_path_type=True)

    for py_file in data_dir.glob('*.py'):
        if py_file.name == 'config.py':
            continue
        if py_file.name.startswith('_') or py_file.name.startswith('.'):
            continue

        target = cfg_dir / py_file.name
        if target.exists():
            continue

        shutil.move(str(py_file), str(target))


def find_config_path(config_name: str, as_path_type=True) -> str | Path | None:
    """
    通过 config 名字定位配置文件路径。
    - config_name == 'config' 时走 debug/非debug 特殊处理
    - 其他名字在 data/cfg/ 下遍历查找
    :param config_name: 配置名（不含 .py 后缀）
    :param as_path_type: 是否返回Path对象
    :return: 配置文件路径，未找到返回 None
    """
    # config.py 特殊处理：位置取决于 debug 模式
    if config_name == 'config':
        if is_debug:
            return get_file_path('data', 'config.py', as_path_type=as_path_type)
        return get_backtest_file_path('config.py', as_path_type=as_path_type)

    # 其他 config：在 data/cfg/ 下遍历查找
    cfg_root = get_cfg_root_path(as_path_type=True)
    if cfg_root.exists():
        for py_file in cfg_root.rglob(f'{config_name}.py'):
            if py_file.is_file():
                if as_path_type:
                    return py_file
                return str(py_file)
    return None


def get_data_path(*paths, as_path_type=True):
    _p = get_folder_by_root(fuel_data_path, *paths)
    if as_path_type:
        return Path(_p)
    return _p


def get_data_file_path(*paths, as_path_type=True):
    parent = get_folder_by_root(fuel_data_path, *paths[:-1])
    _p = os.path.join(parent, paths[-1])
    if as_path_type:
        return Path(_p)
    return str(_p)


if __name__ == '__main__':
    """
    DEMO
    """
    print(get_file_path('data', 'xxx.pkl'))
    print(get_folder_path('logs'))
    print(get_folder_by_root('data', 'center', 'yyds', auto_create=False))
