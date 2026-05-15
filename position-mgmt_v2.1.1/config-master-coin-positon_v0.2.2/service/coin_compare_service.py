# -*- coding: utf-8 -*-
"""
选币回测/实盘对比菜单的后端服务层。

参考设计文档：docs/superpowers/specs/2026-04-08-coin-compare-api-design.md
"""

from __future__ import annotations

import json
import re
import shutil
import sys
import time
import uuid
import zipfile as _zipfile
from datetime import datetime
from pathlib import Path

from utils.path_kit import get_backtest_folder_path, get_folder_path

_STRATEGY_NAME_PATTERN = re.compile(r"^[\w\u4e00-\u9fff\-]+$")
_TIME_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")

# 网页版从对比结果目录读取的 6 个 JSON 切片名（不含 .json 扩展名；
# `_read_json_slice` 会在读盘时自己拼 .json）
WEB_PAYLOAD_FILES = ("head", "curves", "ratio", "selection", "hour_pool", "factor")


def _strategy_root(strategy_name: str) -> Path:
    """解析 <backtest>/data/选币对比/<strategy_name>/。

    调用者必须先经过 `_safe_strategy_name` 白名单校验 —— 本函数不做重复校验。
    """
    return get_backtest_folder_path("data", "选币对比", strategy_name, auto_create=False)


def _result_root(strategy_name: str) -> Path:
    """解析 <backtest>/data/选币对比/<strategy_name>/对比结果/。

    调用者必须先经过 `_safe_strategy_name` 白名单校验 —— 本函数不做重复校验。
    """
    return _strategy_root(strategy_name) / "对比结果"


def _backtest_pool_root() -> Path:
    """解析 <backtest>/data/子策略回测结果/。"""
    return get_backtest_folder_path("data", "子策略回测结果", auto_create=False)


def _import_temp_root() -> Path:
    """导入临时工作目录 <project>/data/temp/coin_compare_import/。"""
    return get_folder_path("data", "temp", "coin_compare_import", auto_create=True)


def _coin_compare_script_path() -> Path:
    """解析对比脚本的绝对路径。"""
    return get_backtest_folder_path("tools", "选币回测实盘对比.py", auto_create=False)


def _run_compare_script(python_exec: str, py_file: Path, env: dict) -> None:
    """薄封装 config_service.execute_backtest_script。

    两个目的：
    1. 测试时可整体 monkeypatch 本函数，避免真起 subprocess。
    2. config_service 是个 1000+ 行的巨型模块，这里用函数体内延迟 import
       把它隔离到运行时，防止未来双向依赖爆雷（目前无实际循环引用）。

    调用者必须先经过 `_safe_strategy_name` 白名单校验 —— 本函数不做重复校验。
    """
    from service.config_service import config_service
    config_service.execute_backtest_script(python_exec, py_file, env=env)


def _safe_strategy_name(name: str) -> str:
    """白名单校验 strategy_name，防止路径注入。

    允许 Python `\\w` 识别的所有 Unicode 字母（含英文、CJK、其他语言字母）、
    数字、下划线、连字符。阻断 `/`, `\\`, `..`, 空格等路径注入字符。
    """
    cleaned = (name or "").strip()
    if not cleaned or not _STRATEGY_NAME_PATTERN.match(cleaned):
        raise ValueError(
            f"strategy_name 含非法字符或为空: {name!r}"
            "（仅允许字母、数字、下划线、连字符）"
        )
    return cleaned


def _read_json_slice(strategy_name: str, slice_name: str) -> object:
    """读 `<对比结果>/<slice_name>.json` 并反序列化。

    调用者必须先经过 `_safe_strategy_name` 白名单校验 —— 本函数不做重复校验。
    失败场景（FileNotFoundError / json.JSONDecodeError）直接抛出，
    由路由层翻译成用户可见错误。
    """
    path = _result_root(strategy_name) / f"{slice_name}.json"
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _filter_by_time_range(
        rows: list,
        time_col: str,
        start: str | None,
        end: str | None,
) -> list:
    """按时间字符串闭区间过滤 rows。

    依赖：rows 里每一行的 time_col 字段都是 `YYYY-MM-DD HH:MM:SS` 定长字符串，
    字典序 = 时间序。缺失 / None / 非字符串的 time_col 会被静默跳过，不满足
    此前提的数据不应进入过滤路径。

    start 和 end 都为 None 时返回 rows 的浅拷贝（保持与过滤路径的返回一致性）。
    """
    if start is None and end is None:
        return list(rows)
    result = []
    for row in rows:
        value = row.get(time_col)
        if not isinstance(value, str):
            continue
        if start is not None and value < start:
            continue
        if end is not None and value > end:
            continue
        result.append(row)
    return result


def _filter_column_dict_by_time_range(
        data: dict,
        start: str | None,
        end: str | None,
) -> dict:
    """按时间范围过滤 ECharts 列式字典（同长度的 time/col_a/col_b... 平行 list）。

    data 形如 `{"time": [...], "backtest_nav": [...], ...}`。过滤会保持所有平行列
    的下标一致。非平行列（长度不等于 time）原样返回。

    start 和 end 都为 None 时返回同构的拷贝（不共享原 list）。
    """
    times = data.get("time", []) if isinstance(data, dict) else []
    # 先做全量拷贝，避免共享引用
    if not isinstance(times, list):
        return {k: (list(v) if isinstance(v, list) else v) for k, v in (data or {}).items()}

    if start is None and end is None:
        return {k: (list(v) if isinstance(v, list) else v) for k, v in data.items()}

    keep_indices: list[int] = []
    for i, t in enumerate(times):
        if not isinstance(t, str):
            continue
        if start is not None and t < start:
            continue
        if end is not None and t > end:
            continue
        keep_indices.append(i)

    result: dict = {}
    time_len = len(times)
    for key, values in data.items():
        if isinstance(values, list) and len(values) == time_len:
            result[key] = [values[i] for i in keep_indices]
        elif isinstance(values, list):
            result[key] = list(values)
        else:
            result[key] = values
    return result


def _parse_time_range(start: str | None, end: str | None) -> tuple[str | None, str | None]:
    """校验并规范化 start_time/end_time 参数对。

    规则：
    - 都为 None → (None, None)
    - 只传一个 → ValueError("... 成对传入 ...")
    - 格式不合法 → ValueError("时间格式不合法 ...")
    - start > end → ValueError("start_time 不能晚于 end_time")
    """
    if start is None and end is None:
        return None, None
    if start is None or end is None:
        raise ValueError("start_time 和 end_time 必须成对传入")
    if not _TIME_PATTERN.match(start) or not _TIME_PATTERN.match(end):
        raise ValueError("时间格式不合法，期望 YYYY-MM-DD HH:MM:SS")
    if start > end:
        raise ValueError("start_time 不能晚于 end_time")
    return start, end


def _resolve_stale(strategy_name: str) -> tuple[str | None, bool]:
    """返回 (last_generated_at ISO 字符串 | None, stale bool)。

    - strategy 未导入 → (None, False)
    - 已导入但未生成 → (None, False)
    - 已生成：对比 head.json 和 strategy 目录下（排除 对比结果/ 子目录）的最新 mtime

    调用者必须先经过 `_safe_strategy_name` 白名单校验 —— 本函数不做重复校验。
    """
    result_dir = _result_root(strategy_name)
    head_path = result_dir / "head.json"
    if not head_path.exists():
        return None, False

    head_mtime = head_path.stat().st_mtime
    last_generated_at = datetime.fromtimestamp(head_mtime).strftime("%Y-%m-%d %H:%M:%S")

    # 扫 strategy_root 递归所有文件，排除 对比结果/ 子目录。
    # 必须排除：否则生成 head.json 的那一刻对比结果/ 下其他切片 mtime 会被
    # 当成新的导入数据，导致刚生成的结果立即显示为 stale。
    strat_root = _strategy_root(strategy_name)
    if not strat_root.exists():
        return last_generated_at, False

    latest_import_mtime = 0.0
    for path in strat_root.rglob("*"):
        if result_dir in path.parents or path == result_dir:
            continue
        if not path.is_file():
            continue
        try:
            latest_import_mtime = max(latest_import_mtime, path.stat().st_mtime)
        except OSError:
            continue

    stale = latest_import_mtime > head_mtime
    return last_generated_at, stale


def _smart_unwrap(extracted_root: Path) -> Path:
    """识别 zip 顶层是否有一层不必要的包装目录，有则返回剥壳后的真实根。

    剥壳规则：extracted_root 下**只有 1 个**条目、且该条目是目录、且它的子目录里
    包含至少 2 个三件套组件（账户信息 / 子策略回测结果 / cache），则视为包装层。

    Returns:
        Path: 剥壳后的真实根目录；未剥壳时返回入参 `extracted_root`。
    """
    entries = [p for p in extracted_root.iterdir() if not p.name.startswith(".")]
    if len(entries) != 1 or not entries[0].is_dir():
        return extracted_root

    candidate = entries[0]
    child_names = {p.name for p in candidate.iterdir()}
    has_account = any(
        (candidate / name / "账户信息").is_dir()
        for name in child_names
    )
    has_pool = "子策略回测结果" in child_names
    has_cache = "cache" in child_names

    hit_count = sum([has_account, has_pool, has_cache])
    if hit_count >= 2:
        return candidate
    return extracted_root


def _detect_three_piece_set(root: Path) -> dict:
    """校验 root 下是否有合法的三件套：唯一账户目录 + 唯一池子目录 + 非空 cache。

    Returns:
        {"account_name": str, "pool_name": str}

    Raises:
        ValueError: 任何校验失败
    """
    # 1) 唯一账户目录（任意子目录下含 账户信息/）
    account_dirs = [
        p for p in root.iterdir()
        if p.is_dir() and (p / "账户信息").is_dir()
    ]
    if len(account_dirs) != 1:
        raise ValueError(f"未找到唯一账户目录（找到 {len(account_dirs)} 个）")

    # 2) 唯一池子目录
    pool_parent = root / "子策略回测结果"
    if not pool_parent.is_dir():
        raise ValueError("实盘子策略池子目录不唯一（未找到 子策略回测结果/）")
    pool_dirs = [p for p in pool_parent.iterdir() if p.is_dir()]
    if len(pool_dirs) != 1:
        raise ValueError(f"实盘子策略池子目录不唯一（找到 {len(pool_dirs)} 个）")

    # 3) cache 目录存在且非空
    cache_dir = root / "cache"
    if not cache_dir.is_dir():
        raise ValueError("cache 目录不存在")
    if not any(cache_dir.iterdir()):
        raise ValueError("cache 目录为空")

    return {
        "account_name": account_dirs[0].name,
        "pool_name": pool_dirs[0].name,
    }


def list_strategies() -> list[dict]:
    """扫 <backtest>/data/子策略回测结果/ 下的非空目录，返回每个 strategy 的状态。"""
    pool_root = _backtest_pool_root()
    if not pool_root.exists():
        return []

    strategies = []
    for entry in sorted(pool_root.iterdir()):
        if not entry.is_dir():
            continue
        # 过滤空目录（无子目录和无文件）；忽略 .DS_Store 等隐藏条目，
        # 保持与 `_smart_unwrap` 一致。
        try:
            entries = [p for p in entry.iterdir() if not p.name.startswith(".")]
        except OSError:
            continue
        if not entries:
            continue

        name = entry.name
        strat_dir = _strategy_root(name)
        imported = strat_dir.is_dir()
        last_generated_at, stale = _resolve_stale(name) if imported else (None, False)
        generated = last_generated_at is not None

        strategies.append({
            "name": name,
            "imported": imported,
            "generated": generated,
            "last_generated_at": last_generated_at,
            "stale": stale,
        })
    return strategies


def import_zip(strategy_name: str, zip_bytes: bytes, filename: str) -> dict:
    """导入 zip：解压 → 智能剥壳 → 过滤对比结果/ → 严格校验 → 覆盖目标目录。

    失败分支：清 temp + 不 touch 目标目录，抛 ValueError 给路由层。

    Returns:
        {"strategy_name": str, "account_name": str, "pool_name": str}
    """
    strategy_name = _safe_strategy_name(strategy_name)

    if not filename.lower().endswith(".zip"):
        raise ValueError("只支持 .zip 格式文件")

    # 验证 strategy_name 在回测策略池里
    pool_root = _backtest_pool_root()
    if not (pool_root / strategy_name).is_dir():
        raise ValueError(f"strategy 不存在: {strategy_name}")

    temp_root = _import_temp_root()
    work_dir = temp_root / uuid.uuid4().hex
    work_dir.mkdir(parents=True)
    extracted = work_dir / "extracted"
    extracted.mkdir()

    try:
        # 1) 写 zip 到 temp
        zip_path = work_dir / "origin.zip"
        zip_path.write_bytes(zip_bytes)

        # 2) 解压
        # 注：zipfile.extractall 已对 zip slip（../ 路径穿越）做了 native 防御，
        # 但不防软链攻击和 zip bomb。本工具面向本机管理员使用，信任上传源，
        # 不额外加符号链接 / 解压大小上限。
        try:
            with _zipfile.ZipFile(zip_path) as zf:
                zf.extractall(extracted)
        except _zipfile.BadZipFile as exc:
            raise ValueError(f"zip 文件损坏或格式错误: {exc}") from exc

        # 3) 智能剥壳
        real_root = _smart_unwrap(extracted)

        # 4) 过滤 对比结果/
        obsolete = real_root / "对比结果"
        if obsolete.exists():
            shutil.rmtree(obsolete)

        # 5) 严格校验
        info = _detect_three_piece_set(real_root)

        # 6) 通过 → 覆盖目标目录
        target = _strategy_root(strategy_name)
        if target.exists():
            shutil.rmtree(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(real_root), str(target))

        return {
            "strategy_name": strategy_name,
            "account_name": info["account_name"],
            "pool_name": info["pool_name"],
        }

    finally:
        # 无论成败都清 temp
        if work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)


def generate(strategy_name: str) -> dict:
    """同步触发对比脚本，返回 {strategy_name, generated_at, duration_seconds}。

    触发流程：
    1. 白名单校验 strategy_name
    2. 前置检查数据目录 + 脚本文件存在
    3. 调 _run_compare_script 同步跑脚本（通过 env var 传 strategy_name）
    4. 后置检查 head.json 落地
    5. 返回 head.json mtime 格式化 + subprocess wall-clock 耗时
    """
    strategy_name = _safe_strategy_name(strategy_name)

    if not _strategy_root(strategy_name).exists():
        raise ValueError(f"strategy 尚未导入实盘数据: {strategy_name}")

    script_path = _coin_compare_script_path()
    if not script_path.exists():
        raise RuntimeError(f"未找到对比脚本: {script_path}")

    t_start = time.monotonic()
    try:
        _run_compare_script(
            sys.executable,
            script_path,
            env={"COIN_COMPARE_STRATEGY_NAME": strategy_name},
        )
    except Exception as exc:
        # execute_backtest_script 抛出时，把 stderr 尾部暴露给上层
        raise RuntimeError(f"对比脚本执行失败: {exc}") from exc

    duration_seconds = round(time.monotonic() - t_start, 2)

    head_path = _result_root(strategy_name) / "head.json"
    if not head_path.exists():
        raise RuntimeError("对比脚本执行成功但未生成 head.json，请检查脚本实现")

    generated_at = datetime.fromtimestamp(head_path.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")

    return {
        "strategy_name": strategy_name,
        "generated_at": generated_at,
        "duration_seconds": duration_seconds,
    }


def read_head(strategy_name: str) -> dict:
    """读 head.json 并补上 last_generated_at / stale。

    head.json 已是新结构：common_time_range 是 1h 时间点 list，
    sub_strategy_curves_overview 内含所有子策略的迷你曲线。
    head 接口不接受 sub_strategy_name / start_time / end_time，返回全量。
    """
    strategy_name = _safe_strategy_name(strategy_name)
    head = _read_json_slice(strategy_name, "head")
    if not isinstance(head, dict):
        raise RuntimeError("head.json 顶层结构异常，应为 dict")
    last_generated_at, stale = _resolve_stale(strategy_name)
    head["last_generated_at"] = last_generated_at
    head["stale"] = stale
    return head


def _find_sub_strategy_item(items: list, sub_strategy_name: str) -> dict:
    """在 list[{name, ...}] 中按 name 精确匹配。找不到则抛 ValueError。"""
    if not isinstance(items, list):
        raise RuntimeError("期望 list[{name, ...}] 结构")
    for item in items:
        if isinstance(item, dict) and item.get("name") == sub_strategy_name:
            return item
    raise ValueError(f"子策略不存在: {sub_strategy_name}")


def read_curves(
        strategy_name: str,
        sub_strategy_name: str | None,
        start_time: str | None,
        end_time: str | None,
) -> dict:
    """读 curves.json。

    - 不传 sub_strategy_name → 返回 total 切片 {time, backtest_nav, live_nav, excess_nav}
    - 传 sub_strategy_name → 返回 sub_strategies 里 name 匹配项的相同形状（name 字段剥掉）
    - start_time/end_time 对返回的 time 列做闭区间裁切
    """
    strategy_name = _safe_strategy_name(strategy_name)
    start, end = _parse_time_range(start_time, end_time)
    curves = _read_json_slice(strategy_name, "curves")
    if not isinstance(curves, dict):
        raise RuntimeError("curves.json 顶层结构异常，应为 dict")

    if sub_strategy_name is None:
        slice_data = curves.get("total") or {}
    else:
        item = _find_sub_strategy_item(curves.get("sub_strategies", []), sub_strategy_name)
        slice_data = {k: v for k, v in item.items() if k != "name"}

    return _filter_column_dict_by_time_range(slice_data, start, end)


def read_ratio(
        strategy_name: str,
        sub_strategy_name: str | None,
        start_time: str | None,
        end_time: str | None,
) -> dict:
    """读 ratio.json。

    ratio 没有 total 维度（脚本数据本身无"总仓位"曲线）。
    - 不传 sub_strategy_name → 返回 {sub_strategies: [<全部>]} （每条各自按时间裁切）
    - 传 sub_strategy_name → 返回 {sub_strategies: [<单条>]}（形状保持一致，list 里仅 1 项）
    """
    strategy_name = _safe_strategy_name(strategy_name)
    start, end = _parse_time_range(start_time, end_time)
    ratio = _read_json_slice(strategy_name, "ratio")
    if not isinstance(ratio, dict):
        raise RuntimeError("ratio.json 顶层结构异常，应为 dict")

    sub_strategies_all = ratio.get("sub_strategies") or []
    if sub_strategy_name is None:
        selected = sub_strategies_all
    else:
        selected = [_find_sub_strategy_item(sub_strategies_all, sub_strategy_name)]

    filtered: list[dict] = []
    for item in selected:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        body = {k: v for k, v in item.items() if k != "name"}
        filtered_body = _filter_column_dict_by_time_range(body, start, end)
        filtered.append({"name": name, **filtered_body})

    return {"sub_strategies": filtered}


def read_sub_strategies(strategy_name: str) -> list:
    """从 head.json 里抽出当前策略的子策略名字 list。

    数据来源：`head.sub_strategy_curves_overview.items[*].name`。
    head.json 不存在时由装饰器翻译成"尚未生成"；存在但 overview 缺失时返回 []。
    """
    strategy_name = _safe_strategy_name(strategy_name)
    head = _read_json_slice(strategy_name, "head")
    if not isinstance(head, dict):
        raise RuntimeError("head.json 顶层结构异常，应为 dict")
    overview = head.get("sub_strategy_curves_overview") or {}
    items = overview.get("items") or []
    if not isinstance(items, list):
        return []
    names: list[str] = []
    for item in items:
        if isinstance(item, dict) and isinstance(item.get("name"), str):
            names.append(item["name"])
    return names


def read_selection(
        strategy_name: str,
        sub_strategy_name: str | None,
        start_time: str | None,
        end_time: str | None,
) -> dict:
    """读 selection.json。

    返回形状：`{diff_count_series: {time, count}, detail: [...]}`
    - 不传 sub_strategy_name → diff_count_series 用 total、detail 全量
    - 传 sub_strategy_name → diff_count_series 用对应子策略、detail 按 sub_strategy 过滤
    - start_time/end_time 对 diff_count_series 的 time 轴 + detail 的 time 字段同步裁切
    """
    strategy_name = _safe_strategy_name(strategy_name)
    start, end = _parse_time_range(start_time, end_time)
    payload = _read_json_slice(strategy_name, "selection")
    if not isinstance(payload, dict):
        raise RuntimeError("selection.json 顶层结构异常，应为 dict")

    diff_count_series_section = payload.get("diff_count_series") or {}
    if sub_strategy_name is None:
        series = diff_count_series_section.get("total") or {"time": [], "count": []}
    else:
        series = _find_sub_strategy_item(
            diff_count_series_section.get("sub_strategies", []),
            sub_strategy_name,
        )
        series = {k: v for k, v in series.items() if k != "name"}
    filtered_series = _filter_column_dict_by_time_range(series, start, end)

    detail_rows = payload.get("detail") or []
    if sub_strategy_name is not None:
        detail_rows = [r for r in detail_rows if isinstance(r, dict) and r.get("sub_strategy") == sub_strategy_name]
    filtered_detail = _filter_by_time_range(detail_rows, "time", start, end)

    return {
        "diff_count_series": filtered_series,
        "detail": filtered_detail,
    }


def read_factor(
        strategy_name: str,
        sub_strategy_name: str | None,
        start_time: str | None,
        end_time: str | None,
) -> dict:
    """读 factor.json。

    返回形状：`{impact_rank: {factor, diff_count}, detail: [...]}`
    - 不传 sub_strategy_name → impact_rank 用 total、detail 全量 long-format
    - 传 sub_strategy_name → impact_rank 切换到对应子策略、detail 按 sub_strategy 过滤
    - start_time/end_time 仅对 detail 的 time 字段裁切（impact_rank 是预聚合的，不动）
    """
    strategy_name = _safe_strategy_name(strategy_name)
    start, end = _parse_time_range(start_time, end_time)
    payload = _read_json_slice(strategy_name, "factor")
    if not isinstance(payload, dict):
        raise RuntimeError("factor.json 顶层结构异常，应为 dict")

    impact_section = payload.get("impact_rank") or {}
    if sub_strategy_name is None:
        impact = impact_section.get("total") or {"factor": [], "diff_count": []}
    else:
        impact = _find_sub_strategy_item(
            impact_section.get("sub_strategies", []),
            sub_strategy_name,
        )
        impact = {k: v for k, v in impact.items() if k != "name"}

    detail_rows = payload.get("detail") or []
    if sub_strategy_name is not None:
        detail_rows = [r for r in detail_rows if isinstance(r, dict) and r.get("sub_strategy") == sub_strategy_name]
    filtered_detail = _filter_by_time_range(detail_rows, "time", start, end)

    return {
        "impact_rank": impact,
        "detail": filtered_detail,
    }


def read_hour_pool(
        strategy_name: str,
        sub_strategy_name: str | None,  # noqa: ARG001 — 静默忽略，仅为路由层形状一致
        start_time: str | None,
        end_time: str | None,
) -> dict:
    """读 hour_pool.json。

    返回形状：`{detail: [...]}`。`sub_strategy_name` 接受但静默忽略
    （hour_pool 没有子策略维度，所有子策略共享相同的时间点池子对比）。
    """
    strategy_name = _safe_strategy_name(strategy_name)
    start, end = _parse_time_range(start_time, end_time)
    payload = _read_json_slice(strategy_name, "hour_pool")
    if not isinstance(payload, dict):
        raise RuntimeError("hour_pool.json 顶层结构异常，应为 dict")

    detail_rows = payload.get("detail") or []
    return {"detail": _filter_by_time_range(detail_rows, "time", start, end)}
