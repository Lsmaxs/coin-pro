# -*- coding: utf-8 -*-
"""
邢不行｜策略分享会
选股策略框架𝓟𝓻𝓸

版权所有 ©️ 邢不行
微信: xbx1717

本代码仅供个人学习使用，未经授权不得复制、修改或用于商业用途。

Author: 邢不行
"""
from __future__ import annotations

import argparse
import gc
import json
import os
import math
from numbers import Real
import re
from html import escape
from dataclasses import dataclass
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from collections.abc import Callable

import pandas as pd

CSV_ENCODINGS = ("utf-8-sig", "utf-8", "gbk", "gb2312", "cp936")
RATIO_DECIMALS = 4
ACCOUNT_EQUITY_LAG_HOURS = 1
REPORT_SECTION_TITLES = (
    "总策略资金曲线对比",
    "子策略资金曲线对比",
    "仓位比例对比",
    "子策略选币对比",
    "当小时币种池对比",
    "因子值差异表",
)
JSON_KEY_MAP = {
    "策略名": "strategy_name",
    "账户名": "account_name",
    "总分": "overall_score",
    "等级": "grade",
    "模块等级": "grade",
    "摘要": "summary",
    "因子一致度": "factor_consistency_score",
    "因子一致度等级": "factor_consistency_grade",
    "因子一致度摘要": "factor_consistency_summary",
    "总策略摘要": "total_curve_summary",
    "子策略摘要": "substrategy_curve_summary",
    "仓位摘要": "ratio_summary",
    "选币摘要": "selection_summary",
    "模块": "module",
    "分数": "score",
    "模块分数": "score",
    "共同时间点数": "common_points",
    "共同开始": "common_start",
    "共同结束": "common_end",
    "本地回测终点净值": "backtest_end_nav",
    "基金净值法实盘终点净值": "live_fund_method_end_nav",
    "原始实盘终点净值": "live_raw_end_nav",
    "回测分钟偏移": "backtest_minute_offset",
    "实盘分钟偏移": "live_minute_offset",
    "图表说明": "chart_note",
    "子策略": "sub_strategy",
    "成分策略": "component",
    "终点偏离": "end_gap",
    "共同时间范围": "common_time_range",
    "平均绝对偏差": "mean_abs_diff",
    "比较小时数": "compared_hours",
    "差异小时数": "diff_hours",
    "差异币种行数": "diff_symbol_rows",
    "差异明细行数": "diff_rows",
    "字段数": "field_count",
    "状态": "status",
    "时间": "time",
    "币种": "symbol",
    "来源": "source",
    "一致度": "consistency",
    "回测仅有": "backtest_only",
    "实盘仅有": "live_only",
    "回测_spot_当小时币种数量": "backtest_spot_symbol_count",
    "实盘_spot_当小时币种数量": "live_spot_symbol_count",
    "回测_swap_当小时币种数量": "backtest_swap_symbol_count",
    "实盘_swap_当小时币种数量": "live_swap_symbol_count",
    "当小时币种池差异明细": "hour_pool_diff_detail",
    "回测净值": "backtest_nav",
    "基金净值法实盘净值": "live_fund_method_nav",
    "原始实盘净值": "live_raw_nav",
    "实盘净值": "live_nav",
    "超额曲线": "excess_curve",
    "回测仓位比例": "backtest_ratio",
    "实盘仓位比例": "live_ratio",
    "回测_close": "backtest_close",
    "实盘_close": "live_close",
    "总策略资金曲线对比": "total_curve",
    "子策略资金曲线对比": "substrategy_curve",
    "仓位比例对比": "ratio_compare",
    "子策略选币对比": "selection_compare",
    "当小时币种池对比": "hour_pool_compare",
    "因子值差异表": "factor_diff",
    "缺失与告警区": "alerts",
}
JSON_KEY_RULES = (
    ("回测_", "backtest_"),
    ("实盘_", "live_"),
)


@dataclass(slots=True)
class CompareConfig:
    """选币回测与实盘对比工具的运行配置。

    Args:
        strategy_name: 策略名称，用于定位 data/选币对比 下的目录。
        compare_mode: 对比模式，当前任务阶段保持默认的 live_consistent。
        save_detail_csv: 是否输出明细 CSV，当前任务阶段默认关闭。
        utc_offset: 实盘账户资金数据相对 UTC0 的时差，仅用于修正 equity/transfer 时间。
        show_progress: 是否在运行过程中打印阶段进度。
    """

    strategy_name: str
    compare_mode: str = "live_consistent"
    save_detail_csv: bool = False
    utc_offset: int = 8
    show_progress: bool = False


@dataclass(slots=True)
class CompareContext:
    """选币对比任务所需的完整目录上下文。

    Args:
        project_root: 项目根目录。
        compare_root: 当前策略的实盘对比根目录，即 data/选币对比/<strategy_name>。
        account_dir: 唯一账户目录，形如 <compare_root>/<account>/账户信息。
        strategy_pool_dir: 回测策略池目录，固定为 data/子策略回测结果/<strategy_name>。
        live_pool_dir: 实盘子策略结果唯一目录，形如 <compare_root>/子策略回测结果/<pool_name>，
            包含各子策略的 选币结果.csv、资金曲线.csv 与 仓位比例.csv。
        cache_dir: 实盘 cache 目录，固定为 compare_root/cache。
        output_dir: 对比结果输出目录，固定为 compare_root/对比结果。
    """

    project_root: Path
    compare_root: Path
    account_dir: Path
    strategy_pool_dir: Path
    live_pool_dir: Path
    cache_dir: Path
    output_dir: Path


def read_csv_auto(path: Path, **kwargs) -> pd.DataFrame:
    """按预设编码顺序自动读取 CSV。

    Args:
        path: CSV 文件路径。
        **kwargs: 透传给 pandas.read_csv 的额外参数。

    Returns:
        读取到的 DataFrame。

    Raises:
        UnicodeDecodeError: 当所有候选编码都无法正确解码时抛出最后一次解码异常。
    """

    last_error: UnicodeDecodeError | None = None
    for encoding in CSV_ENCODINGS:
        try:
            return pd.read_csv(path, encoding=encoding, **kwargs)
        except UnicodeDecodeError as exc:
            last_error = exc
    if last_error is not None:
        raise last_error
    raise UnicodeDecodeError("utf-8", b"", 0, 1, "无法读取 CSV 文件")


def _require_unique_dir(candidates: list[Path], empty_error: str, multiple_error: str) -> Path:
    """从候选目录中解析唯一目标目录。

    Args:
        candidates: 候选路径列表。
        empty_error: 当候选为空时抛出的错误信息。
        multiple_error: 当候选超过一个时抛出的错误信息。

    Returns:
        唯一的目标目录路径。

    Raises:
        ValueError: 当候选数量不是 1 时抛出。
    """

    if len(candidates) != 1:
        raise ValueError(multiple_error if len(candidates) > 1 else empty_error)
    return candidates[0]


def _shift_live_account_time(series: pd.Series, utc_offset: int) -> pd.Series:
    """把实盘账户资金数据从本地时区纠正到 UTC0。"""

    result = pd.to_datetime(series)
    if utc_offset:
        result = result - pd.Timedelta(hours=utc_offset)
    return result


def _to_naive_time(series: pd.Series) -> pd.Series:
    """把时间列统一成无时区时间，但保留原始分钟/秒偏移。"""

    result = pd.to_datetime(series)
    if getattr(result.dt, "tz", None) is not None:
        result = result.dt.tz_localize(None)
    return result


def _align_equity_time_to_target_offset(series: pd.Series, target_minute_offset: int) -> pd.Series:
    """把杂乱的 equity 记录时间映射到目标分钟偏移对应的上一周期标签。"""

    result = _to_naive_time(series)
    anchor = result.dt.floor("h") + pd.Timedelta(minutes=target_minute_offset)
    return anchor.where(result >= anchor, anchor - pd.Timedelta(hours=1))


def _infer_fixed_minute_offset(series: pd.Series, source_name: str) -> int:
    """从时间序列中推导唯一分钟偏移。"""

    normalized = _to_naive_time(series).dropna()
    if normalized.empty:
        raise ValueError(f"{source_name} 缺少可用时间数据，无法判断分钟偏移。")
    minutes = sorted(normalized.dt.minute.unique().tolist())
    if len(minutes) != 1:
        display = ",".join(str(value) for value in minutes[:10])
        raise ValueError(f"{source_name} 的分钟偏移不固定: {display}。")
    return int(minutes[0])


def resolve_compare_context(project_root: Path, strategy_name: str) -> CompareContext:
    """解析选币对比所需的完整目录上下文。

    Args:
        project_root: 项目根目录。
        strategy_name: 策略名称，用于定位实盘目录 data/选币对比/<strategy_name> 与
            回测目录 data/子策略回测结果/<strategy_name>。

    Returns:
        包含账户目录、策略池目录、实盘子策略结果目录及输出目录的上下文对象。

    Raises:
        ValueError: 当账户目录、策略池目录或实盘子策略结果目录不是唯一时抛出。
    """

    compare_root = project_root / "data" / "选币对比" / strategy_name
    account_dir = _require_unique_dir(
        [path for path in compare_root.glob("*/账户信息") if path.is_dir()],
        "未找到账户目录",
        "多个账户目录",
    )
    strategy_pool_dir = project_root / "data" / "子策略回测结果" / strategy_name
    if not strategy_pool_dir.is_dir():
        raise ValueError("未找到策略池目录")
    live_pool_dir = _require_unique_dir(
        [path for path in (compare_root / "子策略回测结果").glob("*") if path.is_dir()],
        "未找到实盘子策略结果目录",
        "多个实盘子策略结果目录",
    )
    return CompareContext(
        project_root=project_root,
        compare_root=compare_root,
        account_dir=account_dir,
        strategy_pool_dir=strategy_pool_dir,
        live_pool_dir=live_pool_dir,
        cache_dir=compare_root / "cache",
        output_dir=compare_root / "对比结果",
    )


def apply_net_fund_reference(df: pd.DataFrame) -> pd.DataFrame:
    """按实盘净值法逻辑构造参考净值序列。

    Args:
        df: 已按时间排序、且从首个 `type == 'log'` 记录开始保留的实盘净值表。
            需要至少包含 `账户总净值` 和 `type` 列。

    Returns:
        增加了 `净值法参考净值`、`份额`、`当前总市值` 列的数据表。

    Notes:
        这里直接复刻 trading 侧 `net_fund` 的核心规则，但把结果列名改成
        `净值法参考净值`，避免依赖运行时工程代码。
    """

    if df.empty:
        return df.copy()

    df = df.copy()
    if "time" in df.columns:
        # 允许直接喂入原始实盘表；先统一时间类型并按时间排序，再做首个 log 截断。
        df["time"] = pd.to_datetime(df["time"])
        df = df.sort_values("time").reset_index(drop=True)

    log_mask = df["type"] == "log"
    if not log_mask.any():
        raise ValueError("实盘净值表中找不到首个 log 记录")

    first_log_index = log_mask.idxmax()
    df = df.loc[first_log_index:].reset_index(drop=True).copy()

    # 首行作为归一化起点，后续所有参考净值都围绕这条记录递推。
    df.loc[0, "净值法参考净值"] = 1.0
    df.loc[0, "份额"] = df.loc[0, "账户总净值"]
    df.loc[0, "当前总市值"] = df.loc[0, "账户总净值"]

    for i in range(1, len(df)):
        # log 行表示常规净值更新，transfer 行表示资金划转，二者的递推口径不同。
        if df.iloc[i]["type"] == "log":
            df.loc[i, "当前总市值"] = df.iloc[i]["账户总净值"]
            df.loc[i, "份额"] = df.iloc[i - 1]["份额"]
            df.loc[i, "净值法参考净值"] = df.loc[i, "当前总市值"] / df.loc[i, "份额"]
        elif df.iloc[i]["type"] == "transfer":
            reduce_cnt = df.iloc[i]["账户总净值"] / df.iloc[i - 1]["净值法参考净值"]
            df.loc[i, "份额"] = df.iloc[i - 1]["份额"] + reduce_cnt
            df.loc[i, "当前总市值"] = df.iloc[i]["账户总净值"] + df.iloc[i - 1]["当前总市值"]
            df.loc[i, "净值法参考净值"] = df.loc[i, "当前总市值"] / df.loc[i, "份额"]
        else:
            # 未知类型按常规净值递推处理，避免把输入数据中的少量脏值直接放大成异常。
            df.loc[i, "当前总市值"] = df.iloc[i]["账户总净值"]
            df.loc[i, "份额"] = df.iloc[i - 1]["份额"]
            df.loc[i, "净值法参考净值"] = df.loc[i, "当前总市值"] / df.loc[i, "份额"]

    return df


def build_live_equity_frame(equity_df: pd.DataFrame, target_minute_offset: int | None = None) -> pd.DataFrame:
    """构造实盘总资金曲线的对比底表。

    Args:
        equity_df: 实盘账户净值原始表，需要至少包含 `time`、`账户总净值`、`type` 列。

    Returns:
        归一化并按时间排序后的资金曲线表，包含 `实盘净值` 和 `净值法参考净值`。

    Raises:
        ValueError: 当输入表中找不到任何 `type == 'log'` 记录时抛出。
    """

    if equity_df.empty:
        return equity_df.copy()

    # 截断与净值法递推统一由 apply_net_fund_reference 完成，这里不再重复。
    df = apply_net_fund_reference(equity_df)

    # 主口径实盘净值直接按首条保留记录归一化，方便与回测曲线做同起点对比。
    first_account_value = df.loc[0, "账户总净值"]
    df["实盘净值"] = df["账户总净值"] / first_account_value

    # equity 事件时间本身比较杂乱；总策略对比时把它映射到实盘策略侧分钟偏移对应的上一周期。
    df["time"] = (
        _align_equity_time_to_target_offset(df["time"], target_minute_offset)
        if target_minute_offset is not None
        else _to_hour_time(df["time"])
    )
    df = df.sort_values("time").drop_duplicates("time", keep="last")

    # 保持输出整洁，便于后续曲线对齐和报告模块直接消费。
    return df.reset_index(drop=True)


def align_equity_frames(backtest_df: pd.DataFrame, live_df: pd.DataFrame, time_col: str) -> pd.DataFrame:
    """按共同时间对齐回测与实盘曲线。

    Args:
        backtest_df: 回测曲线数据。
        live_df: 实盘曲线数据。
        time_col: 用于对齐的时间列名。

    Returns:
        仅保留共同时间点的数据表，并按时间升序排序。
    """

    left = backtest_df.copy()
    right = live_df.copy()
    left[time_col] = pd.to_datetime(left[time_col])
    right[time_col] = pd.to_datetime(right[time_col])
    if left[time_col].duplicated().any() or right[time_col].duplicated().any():
        raise ValueError("时间列存在重复值，无法直接对齐")
    merged = left.merge(right, on=time_col, how="inner")
    return merged.sort_values(time_col).reset_index(drop=True)



def build_excess_curve(df: pd.DataFrame, left_col: str, right_col: str, out_col: str) -> pd.DataFrame:
    """按期收益率差构造超额曲线列。

    Args:
        df: 输入数据表。
        left_col: 左侧曲线列名，通常为实盘曲线。
        right_col: 右侧曲线列名，通常为回测曲线。
        out_col: 输出列名。

    Returns:
        新增 `out_col` 列后的 DataFrame 副本，数值为：
        `cumprod(1 + (left_ret - right_ret) / 2)`。
    """

    result = df.copy()
    left_series = result[left_col].astype(float)
    right_series = result[right_col].astype(float)
    left_ret = left_series.div(left_series.shift(1).replace(0, pd.NA)).sub(1).replace([float("inf"), float("-inf")], pd.NA).fillna(0.0)
    right_ret = right_series.div(right_series.shift(1).replace(0, pd.NA)).sub(1).replace([float("inf"), float("-inf")], pd.NA).fillna(0.0)
    period_excess = 1 + (left_ret - right_ret) / 2
    result[out_col] = period_excess.cumprod()
    return result


def _renormalize_curve_columns(df: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    """把对齐后的曲线列统一重归一化到共同起点 1。

    Args:
        df: 已按共同时间对齐后的曲线表。
        columns: 需要重归一化的曲线列名列表。

    Returns:
        重归一化后的 DataFrame 副本。
    """

    if df.empty:
        return df.copy()

    result = df.copy()
    for column in columns:
        if column not in result.columns:
            continue
        first_value = float(result[column].iloc[0])
        if abs(first_value) <= 1e-12:
            continue
        result[column] = result[column].astype(float) / first_value
    return result


def grade_score(score: float) -> str:
    """把总分映射为固定等级文案。

    Args:
        score: 0 到 100 之间的评分。

    Returns:
        四档中文等级：`差异低`、`差异较低`、`差异中等`、`差异高`。
    """

    if score >= 90:
        return "差异低"
    if score >= 75:
        return "差异较低"
    if score >= 55:
        return "差异中等"
    return "差异高"


def build_auto_summary(score: float, grade: str | None = None) -> str:
    """生成可复用的简短中文自动摘要。

    Args:
        score: 总分。
        grade: 可选的分档等级；未传入时按 `score` 自动推导。

    Returns:
        简短中文判断语句，便于后续总览模块直接复用。
    """

    grade = grade or grade_score(score)
    if grade == "差异低":
        return "整体接近，差异低。"
    if grade == "差异较低":
        return "整体接近，差异较低。"
    if grade == "差异中等":
        return "存在一定差异，差异中等。"
    return "差异较大，差异高。"


def _normalize_optional_text(value: object) -> str | None:
    """把可能为缺失值的对象标准化成可显示文本。"""

    if value is None or pd.isna(value):
        return None
    return str(value)


def _normalize_optional_score(value: object) -> float | None:
    """把可选分数标准化为浮点数；缺失或非法值返回 `None`。"""

    if value is None or pd.isna(value):
        return None
    try:
        score = float(value)
    except (TypeError, ValueError):
        return None
    if pd.isna(score):
        return None
    return score


def _safe_output_stem(name: object) -> str:
    """把展示用表名转换成安全的输出文件名。"""

    stem = re.sub(r"[\\/]+", "_", str(name).strip())
    stem = stem.replace("..", "_")
    stem = re.sub(r'[\x00-\x1f<>:"|?*]+', "_", stem)
    stem = re.sub(r"_+", "_", stem).strip(" ._")
    return stem or "table"


def _render_section_content(content: object) -> str:
    """把 section 内容标准化成 HTML。"""

    if isinstance(content, pd.DataFrame):
        if content.empty:
            return "<p>暂无数据。</p>"
        return content.to_html(index=False, border=0, escape=True)

    if isinstance(content, (list, tuple, set)):
        items = [item for item in (_normalize_optional_text(value) for value in content) if item]
        if not items:
            return "<p>暂无数据。</p>"
        return "<ul>" + "".join(f"<li>{escape(item)}</li>" for item in items) + "</ul>"

    text = _normalize_optional_text(content)
    if text is None:
        return "<p>暂无数据。</p>"
    return f"<p>{escape(text)}</p>"


def _first_existing_path(candidates: list[Path]) -> Path | None:
    """按顺序返回首个存在的候选文件。"""

    for path in candidates:
        if path.exists():
            return path
    return None


def _project_relative_path(path: Path, project_root: Path) -> str:
    """把路径尽量转成相对项目根目录的显示形式。"""

    try:
        return str(path.relative_to(project_root))
    except ValueError:
        return str(path)


def _emit_progress(progress: Callable[[str], None] | None, message: str) -> None:
    """按需输出阶段进度。"""

    if progress is not None:
        progress(message)


def _grade_class_name(grade: object) -> str:
    """把等级文本映射为 HTML/CSS 使用的类名。"""

    normalized = _normalize_optional_text(grade) or "差异高"
    return {
        "差异低": "grade-low",
        "差异较低": "grade-soft",
        "差异中等": "grade-mid",
        "差异高": "grade-high",
    }.get(normalized, "grade-high") if normalized != "输入不足" else "grade-na"


def _filter_hour_pool_display_df(df: pd.DataFrame) -> pd.DataFrame:
    """仅保留真正存在币池差异的小时。"""

    if df.empty or "当小时币种池差异明细" not in df.columns:
        return df.copy()
    result = df.copy()
    keep_mask = result["当小时币种池差异明细"].map(
        lambda value: (_normalize_optional_text(value) or "").strip() != "回测仅有: 无; 实盘仅有: 无"
    )
    return result[keep_mask].reset_index(drop=True)


def _format_display_value(value: object, fixed_decimals: int | None = None) -> str:
    """把任意值格式化成更适合 HTML 表格展示的字符串。"""

    if value is None or pd.isna(value):
        return ""
    if isinstance(value, pd.Timestamp):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if fixed_decimals is not None and isinstance(value, Real) and not isinstance(value, bool):
        return f"{float(value):.{fixed_decimals}f}"
    if isinstance(value, float):
        abs_value = abs(value)
        if abs_value >= 1000:
            return f"{value:,.2f}"
        if abs_value >= 1:
            return f"{value:.4f}".rstrip("0").rstrip(".")
        if abs_value >= 0.01:
            return f"{value:.6f}".rstrip("0").rstrip(".")
        return f"{value:.6g}"
    return str(value)


def _format_display_frame(
    df: pd.DataFrame,
    fixed_decimals_by_column: dict[str, int] | None = None,
) -> pd.DataFrame:
    """生成仅用于 HTML 渲染的格式化表格副本。"""

    if df.empty:
        return df.copy()

    display_df = df.copy()
    for column in display_df.columns:
        column_name = str(column)
        decimals = (fixed_decimals_by_column or {}).get(column_name)
        if column_name == "is_spot":
            display_df[column] = display_df[column].map(
                lambda value: "" if value is None or pd.isna(value) else ("spot" if int(value) == 1 else "swap")
            )
            continue
        display_df[column] = display_df[column].map(
            lambda value, decimals=decimals: _format_display_value(value, decimals)
        )
    return display_df


def _render_stat_grid(
    content: object,
    fixed_decimals_by_label: dict[str, int] | None = None,
) -> str:
    """把单行摘要表或文本渲染成指标卡网格。"""

    if isinstance(content, pd.DataFrame):
        if content.empty:
            return "<div class=\"empty-state\">暂无数据。</div>"
        row = content.iloc[0].to_dict()
        cards = []
        for key, value in row.items():
            text = _format_display_value(value, (fixed_decimals_by_label or {}).get(str(key)))
            if not text:
                continue
            cards.append(
                "<div class=\"stat-chip\">"
                f"<span class=\"stat-label\">{escape(str(key))}</span>"
                f"<strong class=\"stat-value\">{escape(text)}</strong>"
                "</div>"
            )
        return f"<div class=\"stat-grid\">{''.join(cards)}</div>" if cards else "<div class=\"empty-state\">暂无数据。</div>"

    if isinstance(content, (list, tuple, set)):
        items = [item for item in (_normalize_optional_text(value) for value in content) if item]
        if not items:
            return "<div class=\"empty-state\">暂无数据。</div>"
        return "<ul class=\"alert-list\">" + "".join(f"<li>{escape(item)}</li>" for item in items) + "</ul>"

    text = _normalize_optional_text(content)
    if text is None:
        return "<div class=\"empty-state\">暂无数据。</div>"
    return f"<p class=\"section-copy\">{escape(text)}</p>"


def _render_plain_table(df: pd.DataFrame, title: str) -> str:
    """渲染适合小规模摘要表的静态 HTML 表格。"""

    if df.empty:
        return (
            f"<section class=\"module-card summary-table-card\"><h2>{escape(title)}</h2>"
            "<div class=\"empty-state\">暂无数据。</div></section>"
        )

    display_df = _format_display_frame(df)
    table_html = display_df.to_html(
        index=False,
        border=0,
        escape=True,
        classes="report-table compact-table",
        table_id=f"{_safe_output_stem(title)}-table",
    )
    return f"<section class=\"module-card summary-table-card\"><h2>{escape(title)}</h2><div class=\"table-wrap compact-wrap\">{table_html}</div></section>"


def _values_differ(left: object, right: object) -> bool:
    """判断两个单元格值是否存在真实差异。"""

    if (left is None or pd.isna(left)) and (right is None or pd.isna(right)):
        return False
    if left is None or pd.isna(left) or right is None or pd.isna(right):
        return True
    if isinstance(left, Real) and isinstance(right, Real):
        return not math.isclose(float(left), float(right), rel_tol=1e-6, abs_tol=1e-8)
    return str(left) != str(right)


def _render_custom_table_html(
    raw_df: pd.DataFrame,
    display_df: pd.DataFrame,
    table_id: str,
    highlight_pairs: list[tuple[str, str]] | None = None,
) -> str:
    """渲染支持单元格高亮的自定义 HTML 表格。"""

    headers = "".join(f"<th>{escape(str(column))}</th>" for column in display_df.columns)
    body_rows: list[str] = []
    for row_index in range(len(display_df)):
        diff_columns: set[str] = set()
        for left_col, right_col in highlight_pairs or []:
            if left_col in raw_df.columns and right_col in raw_df.columns and _values_differ(raw_df.iloc[row_index][left_col], raw_df.iloc[row_index][right_col]):
                diff_columns.add(left_col)
                diff_columns.add(right_col)

        cells: list[str] = []
        for column in display_df.columns:
            cell_text = escape(str(display_df.iloc[row_index][column]))
            class_attr = ' class="diff-cell"' if column in diff_columns else ""
            cells.append(f"<td{class_attr}>{cell_text}</td>")
        body_rows.append(f"<tr>{''.join(cells)}</tr>")

    return (
        f"<table id=\"{escape(table_id)}\" class=\"report-table data-table\">"
        f"<thead><tr>{headers}</tr></thead>"
        f"<tbody>{''.join(body_rows)}</tbody>"
        "</table>"
    )


def _render_interactive_table_card(
    title: str,
    df: pd.DataFrame,
    table_id: str,
    search_placeholder: str,
    sticky_columns: int = 0,
    fixed_decimals_by_column: dict[str, int] | None = None,
    empty_text: str = "暂无数据",
    highlight_pairs: list[tuple[str, str]] | None = None,
) -> tuple[str, dict[str, object] | None]:
    """渲染带搜索、排序、分页控制的交互表格卡片。"""

    search_id = f"{table_id}-search"
    page_size_id = f"{table_id}-page-size"
    page_info_id = f"{table_id}-page-info"
    prev_id = f"{table_id}-prev"
    next_id = f"{table_id}-next"

    if df.empty:
        html = (
            f"<section class=\"module-card table-card\" id=\"{escape(table_id)}\">"
            f"<div class=\"card-head\"><h2>{escape(title)}</h2></div>"
            f"<div class=\"empty-state\">{escape(empty_text)}。</div></section>"
        )
        return html, None

    sorted_df = df.copy()
    if "时间" in sorted_df.columns:
        sorted_df = sorted_df.sort_values(["时间", *[col for col in ("子策略", "币种") if col in sorted_df.columns]], ascending=[False, True, True][: 1 + sum(col in sorted_df.columns for col in ("子策略", "币种"))], kind="stable").reset_index(drop=True)
    display_df = _format_display_frame(sorted_df, fixed_decimals_by_column=fixed_decimals_by_column)
    if highlight_pairs:
        table_html = _render_custom_table_html(sorted_df, display_df, table_id, highlight_pairs)
    else:
        table_html = display_df.to_html(
            index=False,
            border=0,
            escape=True,
            classes="report-table data-table",
            table_id=table_id,
        )
    html = (
        f"<section class=\"module-card table-card\" id=\"{escape(table_id)}-section\">"
        "<div class=\"card-head\">"
        f"<div><p class=\"eyebrow\">Table</p><h2>{escape(title)}</h2></div>"
        "<div class=\"controls\">"
        f"<input id=\"{escape(search_id)}\" type=\"search\" placeholder=\"{escape(search_placeholder)}\" />"
        f"<select id=\"{escape(page_size_id)}\">"
        "<option value=\"10\" selected>10 条/页</option>"
        "<option value=\"25\">25 条/页</option>"
        "<option value=\"50\">50 条/页</option>"
        "<option value=\"100\">100 条/页</option>"
        "</select>"
        "</div></div>"
        f"<div class=\"table-wrap\">{table_html}</div>"
        "<div class=\"table-footer\">"
        f"<div class=\"page-info\" id=\"{escape(page_info_id)}\">-</div>"
        "<div class=\"page-controls\">"
        f"<button class=\"page-button\" id=\"{escape(prev_id)}\">上一页</button>"
        f"<button class=\"page-button\" id=\"{escape(next_id)}\">下一页</button>"
        "</div></div></section>"
    )
    return html, {
        "tableId": table_id,
        "searchId": search_id,
        "pageSizeId": page_size_id,
        "pageInfoId": page_info_id,
        "prevId": prev_id,
        "nextId": next_id,
        "scrollSelector": ".table-wrap",
        "stickyColumns": sticky_columns,
    }


def _render_plotly_figure(fig: object, plotly_state: dict[str, bool]) -> str:
    """把 Plotly figure 渲染成 HTML；若缺少依赖则优雅降级。"""

    try:
        from plotly.offline import plot
    except ImportError:
        return "<div class=\"empty-state\">当前环境缺少 Plotly，图表已降级。</div>"

    include_plotlyjs = not plotly_state.get("included", False)
    plotly_state["included"] = True
    return plot(
        fig,
        include_plotlyjs=include_plotlyjs,
        output_type="div",
        config={
            "displaylogo": False,
            "responsive": True,
            "modeBarButtonsToRemove": [
                "lasso2d",
                "select2d",
                "autoScale2d",
                "toggleSpikelines",
            ],
        },
    )


def _add_excess_band_traces(
    figure: object,
    x_values: pd.Series,
    y_values: pd.Series,
    trace_name: str,
    line_color: str,
    legendrank: int,
    legendgroup: str | None = None,
    secondary_y: bool = True,
    positive_fillcolor: str = "rgba(15,118,110,0.18)",
    negative_fillcolor: str = "rgba(201,92,55,0.18)",
) -> None:
    """以 1 为基线绘制超额曲线和双向阴影。"""

    import plotly.graph_objects as go

    baseline = [1.0] * len(y_values)
    positive_band = [float(value) if pd.notna(value) and float(value) >= 1.0 else 1.0 for value in y_values]
    negative_band = [float(value) if pd.notna(value) and float(value) <= 1.0 else 1.0 for value in y_values]
    hidden_line = {"color": "rgba(0,0,0,0)", "width": 0}

    figure.add_trace(
        go.Scatter(
            x=x_values,
            y=baseline,
            mode="lines",
            line=hidden_line,
            hoverinfo="skip",
            showlegend=False,
            legendgroup=legendgroup,
        ),
        secondary_y=secondary_y,
    )
    figure.add_trace(
        go.Scatter(
            x=x_values,
            y=positive_band,
            mode="lines",
            fill="tonexty",
            fillcolor=positive_fillcolor,
            line=hidden_line,
            hoverinfo="skip",
            showlegend=False,
            legendgroup=legendgroup,
        ),
        secondary_y=secondary_y,
    )
    figure.add_trace(
        go.Scatter(
            x=x_values,
            y=baseline,
            mode="lines",
            line=hidden_line,
            hoverinfo="skip",
            showlegend=False,
            legendgroup=legendgroup,
        ),
        secondary_y=secondary_y,
    )
    figure.add_trace(
        go.Scatter(
            x=x_values,
            y=negative_band,
            mode="lines",
            fill="tonexty",
            fillcolor=negative_fillcolor,
            line=hidden_line,
            hoverinfo="skip",
            showlegend=False,
            legendgroup=legendgroup,
        ),
        secondary_y=secondary_y,
    )
    figure.add_trace(
        go.Scatter(
            x=x_values,
            y=y_values,
            mode="lines",
            name=trace_name,
            legendrank=legendrank,
            legendgroup=legendgroup,
            line={"color": line_color, "width": 2.0},
        ),
        secondary_y=secondary_y,
    )


def _build_compare_chart(
    df: pd.DataFrame,
    title: str,
    primary_series: list[dict[str, object]],
    plotly_state: dict[str, bool],
    yaxis_title: str,
    excess_name: str = "超额曲线(实盘-回测)",
    right_axis_title: str = "超额曲线(实盘-回测)(右轴)",
    chart_height: int = 420,
) -> str:
    """构造单图双轴对比图：左轴展示主曲线，右轴展示超额曲线。"""

    if df.empty:
        return "<div class=\"empty-state\">暂无共同区间，当前无法绘制图表。</div>"

    try:
        import plotly.graph_objects as go
        from plotly.subplots import make_subplots
    except ImportError:
        return "<div class=\"empty-state\">当前环境缺少 Plotly，图表已降级。</div>"

    figure = make_subplots(specs=[[{"secondary_y": True}]])
    for series in primary_series:
        column = str(series["column"])
        if column not in df.columns:
            continue
        figure.add_trace(
            go.Scatter(
                x=df["candle_begin_time"],
                y=df[column],
                mode="lines",
                name=str(series["name"]),
                legendrank=int(series.get("legendrank", len(figure.data) + 1)),
                line={
                    "color": series.get("color", "#1f2937"),
                    "width": series.get("width", 2.4),
                    "dash": series.get("dash", "solid"),
                },
            ),
            secondary_y=False,
        )
    if "超额曲线" in df.columns:
        _add_excess_band_traces(
            figure,
            df["candle_begin_time"],
            df["超额曲线"].astype(float),
            excess_name,
            line_color="#111827",
            legendrank=max([int(series.get("legendrank", index + 1)) for index, series in enumerate(primary_series)], default=0) + 1,
            legendgroup=excess_name,
            secondary_y=True,
        )

        excess_min = float(df["超额曲线"].min())
        excess_max = float(df["超额曲线"].max())
        center = 1.0
        distance = max(abs(excess_min - center), abs(excess_max - center), 0.02)
        padding = max(distance * 0.15, 0.01)
        figure.add_shape(
            type="line",
            xref="paper",
            x0=0,
            x1=1,
            yref="y2",
            y0=1.0,
            y1=1.0,
            line={"color": "rgba(17,24,39,0.35)", "width": 1.2, "dash": "dot"},
        )
        figure.update_yaxes(range=[center - distance - padding, center + distance + padding], secondary_y=True)

    figure.update_layout(
        title={"text": title, "x": 0.01, "xanchor": "left"},
        height=chart_height,
        margin={"l": 38, "r": 38, "t": 72, "b": 36},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(255,255,255,0.72)",
        hovermode="x unified",
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0, "traceorder": "normal"},
        font={"family": '"Avenir Next","Segoe UI","PingFang SC","Hiragino Sans GB",sans-serif', "color": "#201f24"},
    )
    figure.update_xaxes(showgrid=True, gridcolor="rgba(32,31,36,0.08)")
    figure.update_yaxes(
        showgrid=True,
        gridcolor="rgba(32,31,36,0.08)",
        title_text=yaxis_title,
        secondary_y=False,
    )
    figure.update_yaxes(
        showgrid=False,
        title_text=right_axis_title,
        secondary_y=True,
        overlaying="y",
        side="right",
        zeroline=False,
    )
    return _render_plotly_figure(figure, plotly_state)


def _build_multi_ratio_chart(
    df: pd.DataFrame,
    plotly_state: dict[str, bool],
    chart_height: int = 620,
) -> str:
    """把所有子策略的仓位比例与差异曲线绘制到同一张图中。"""

    if df.empty:
        return "<div class=\"empty-state\">暂无共同区间，当前无法绘制图表。</div>"

    try:
        import plotly.graph_objects as go
        from plotly.subplots import make_subplots
    except ImportError:
        return "<div class=\"empty-state\">当前环境缺少 Plotly，图表已降级。</div>"

    palette = [
        "#0f766e",
        "#c95c37",
        "#2563eb",
        "#a16207",
        "#7c3aed",
        "#be185d",
        "#0891b2",
        "#4d7c0f",
    ]
    figure = make_subplots(specs=[[{"secondary_y": True}]])
    for index, (strategy_name, group) in enumerate(df.groupby("子策略", sort=True)):
        color = palette[index % len(palette)]
        line_width = 2.3
        group = group.sort_values("candle_begin_time").reset_index(drop=True)
        figure.add_trace(
            go.Scatter(
                x=group["candle_begin_time"],
                y=group["回测仓位比例"],
                mode="lines",
                name=f"{strategy_name}_回测仓位比例",
                legendrank=index * 10 + 1,
                line={"color": color, "width": line_width, "dash": "solid"},
            ),
            secondary_y=False,
        )
        figure.add_trace(
            go.Scatter(
                x=group["candle_begin_time"],
                y=group["实盘仓位比例"],
                mode="lines",
                name=f"{strategy_name}_实盘仓位比例",
                legendrank=index * 10 + 2,
                line={"color": color, "width": line_width, "dash": "dash"},
            ),
            secondary_y=False,
        )
        _add_excess_band_traces(
            figure,
            group["candle_begin_time"],
            group["超额曲线"].astype(float),
            f"{strategy_name}_差异曲线(实盘-回测)",
            line_color=color,
            legendrank=index * 10 + 3,
            legendgroup=f"{strategy_name}_差异曲线(实盘-回测)",
            secondary_y=True,
        )

    excess_min = float(df["超额曲线"].min())
    excess_max = float(df["超额曲线"].max())
    center = 1.0
    distance = max(abs(excess_min - center), abs(excess_max - center), 0.02)
    padding = max(distance * 0.15, 0.01)
    figure.add_shape(
        type="line",
        xref="paper",
        x0=0,
        x1=1,
        yref="y2",
        y0=1.0,
        y1=1.0,
        line={"color": "rgba(17,24,39,0.35)", "width": 1.2, "dash": "dot"},
    )
    figure.update_yaxes(range=[center - distance - padding, center + distance + padding], secondary_y=True)

    figure.update_layout(
        title={"text": "仓位比例对比", "x": 0.01, "xanchor": "left"},
        height=chart_height,
        margin={"l": 38, "r": 38, "t": 72, "b": 36},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(255,255,255,0.72)",
        hovermode="x unified",
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0, "traceorder": "normal"},
        font={"family": '"Avenir Next","Segoe UI","PingFang SC","Hiragino Sans GB",sans-serif', "color": "#201f24"},
    )
    figure.update_xaxes(showgrid=True, gridcolor="rgba(32,31,36,0.08)")
    figure.update_yaxes(
        showgrid=True,
        gridcolor="rgba(32,31,36,0.08)",
        title_text="仓位比例",
        secondary_y=False,
    )
    figure.update_yaxes(
        showgrid=False,
        title_text="差异曲线(实盘-回测)(右轴)",
        secondary_y=True,
        overlaying="y",
        side="right",
        zeroline=False,
    )
    return _render_plotly_figure(figure, plotly_state)


def render_html(report_payload: dict) -> str:
    """渲染带图表、评分卡片与交互表格的 HTML 报告。

    Args:
        report_payload: 报告数据载荷，约定包含 `summary` 与 `tables`。

    Returns:
        可直接写入文件的 HTML 文本。
    """

    summary = report_payload.get("summary", {}) or {}
    sections = report_payload.get("sections", {}) or {}
    alerts = report_payload.get("alerts", []) or []
    tables = report_payload.get("tables", {}) or {}
    score_summary_df = tables.get("评分汇总", pd.DataFrame())
    total_curve_df = tables.get("总策略资金曲线对比", pd.DataFrame())
    substrategy_curve_df = tables.get("子策略资金曲线对比", pd.DataFrame())
    ratio_compare_df = tables.get("仓位比例对比", pd.DataFrame())
    selection_diff_df = tables.get("子策略选币差异", pd.DataFrame())
    hour_pool_compare_df = tables.get("当小时币种池对比", pd.DataFrame())
    factor_diff_df = tables.get("因子值对比", pd.DataFrame())
    total_summary_df = sections.get("总策略资金曲线对比", pd.DataFrame())
    substrategy_summary_df = sections.get("子策略资金曲线对比", pd.DataFrame())
    ratio_summary_df = sections.get("仓位比例对比", pd.DataFrame())
    selection_summary_df = sections.get("子策略选币对比", pd.DataFrame())
    hour_pool_summary_df = sections.get("当小时币种池对比", pd.DataFrame())
    factor_summary_df = sections.get("因子值差异表", pd.DataFrame())
    display_hour_pool_df = _filter_hour_pool_display_df(
        hour_pool_compare_df if isinstance(hour_pool_compare_df, pd.DataFrame) else pd.DataFrame()
    )
    display_hour_pool_summary_df = (
        pd.DataFrame(
            [
                {
                    "差异小时数": len(display_hour_pool_df),
                    "摘要": "已输出当小时币种池差异明细。" if not display_hour_pool_df.empty else "无差异",
                }
            ]
        )
        if isinstance(hour_pool_summary_df, pd.DataFrame)
        else hour_pool_summary_df
    )
    strategy_name = _normalize_optional_text(
        report_payload.get("strategy_name") or summary.get("strategy_name") or summary.get("策略名")
    )
    account_name = _normalize_optional_text(summary.get("账户名"))
    raw_score = summary.get("总分")
    score = _normalize_optional_score(raw_score)
    grade = _normalize_optional_text(summary.get("等级"))
    summary_text = _normalize_optional_text(summary.get("摘要"))
    if summary_text is None and score is not None:
        summary_text = build_auto_summary(score, grade)
    grade_class = _grade_class_name(grade)
    plotly_state = {"included": False}
    table_configs: list[dict[str, object]] = []

    module_cards: list[str] = []
    score_summary_has_factor = False
    if isinstance(score_summary_df, pd.DataFrame) and not score_summary_df.empty:
        score_summary_has_factor = "因子一致度" in set(score_summary_df.get("模块", pd.Series(dtype=object)).astype(str))
        for _, row in score_summary_df.iterrows():
            module_grade = _normalize_optional_text(row.get("等级"))
            module_score = _normalize_optional_score(row.get("分数"))
            module_summary = _normalize_optional_text(row.get("摘要"))
            summary_html = f"<p class=\"score-copy\">{escape(module_summary)}</p>" if module_summary else ""
            module_cards.append(
                f"<article class=\"score-card {_grade_class_name(module_grade)}\">"
                f"<p class=\"score-label\">{escape(str(row.get('模块', '模块')))}</p>"
                f"<div class=\"score-number\">{escape(_format_display_value(module_score or 0.0))}</div>"
                f"<p class=\"score-grade\">{escape(module_grade or '未评级')}</p>"
                f"{summary_html}"
                "</article>"
            )
    factor_consistency_score = _normalize_optional_score(summary.get("因子一致度"))
    factor_consistency_grade = _normalize_optional_text(summary.get("因子一致度等级"))
    factor_consistency_summary = _normalize_optional_text(summary.get("因子一致度摘要"))
    if (factor_consistency_score is not None or factor_consistency_summary is not None) and not score_summary_has_factor:
        module_cards.append(
            f"<article class=\"score-card {_grade_class_name(factor_consistency_grade)}\">"
            "<p class=\"score-label\">因子一致度</p>"
            f"<div class=\"score-number\">{escape(_format_display_value(factor_consistency_score) if factor_consistency_score is not None else '—')}</div>"
            f"<p class=\"score-grade\">{escape(factor_consistency_grade or '输入不足')}</p>"
            f"<p class=\"score-copy\">{escape(factor_consistency_summary or '暂无摘要。')}</p>"
            "</article>"
        )

    hero_meta_items: list[str] = []
    if strategy_name:
        hero_meta_items.append(f"<span>策略：{escape(strategy_name)}</span>")
    if account_name:
        hero_meta_items.append(f"<span>账户：{escape(account_name)}</span>")
    if score is not None and raw_score is not None and not pd.isna(raw_score):
        hero_meta_items.append(f"<span>总分：{escape(_format_display_value(raw_score))}</span>")
    if grade:
        hero_meta_items.append(f"<span>等级：{escape(grade)}</span>")

    total_series = [
        {"column": "回测净值", "name": "本地回测曲线", "color": "#0f766e", "width": 2.8},
        {"column": "基金净值法实盘净值", "name": "实盘净值曲线(基金净值法)", "color": "#c95c37", "width": 2.8},
    ]
    total_chart_html = _build_compare_chart(
        total_curve_df,
        "总策略资金曲线对比",
        total_series,
        plotly_state,
        "净值",
        excess_name="超额曲线(实盘-回测)(右轴)",
        right_axis_title="超额曲线(实盘-回测)(右轴)",
    )
    total_summary_display_df = (
        total_summary_df.drop(columns=["图表说明", "原始实盘终点净值"], errors="ignore")
        if isinstance(total_summary_df, pd.DataFrame)
        else total_summary_df
    )
    total_chart_note = ""
    if isinstance(total_summary_df, pd.DataFrame) and not total_summary_df.empty and "图表说明" in total_summary_df.columns:
        note_text = _normalize_optional_text(total_summary_df.iloc[0].get("图表说明"))
        if note_text:
            total_chart_note = f"<p class=\"section-copy\">{escape(note_text)}</p>"

    substrategy_chart_cards: list[str] = []
    if isinstance(substrategy_curve_df, pd.DataFrame) and not substrategy_curve_df.empty:
        substrategy_score_map = (
            substrategy_summary_df.set_index("子策略").to_dict("index")
            if isinstance(substrategy_summary_df, pd.DataFrame) and not substrategy_summary_df.empty and "子策略" in substrategy_summary_df.columns
            else {}
        )
        for substrategy_name, group in substrategy_curve_df.groupby("子策略", sort=True):
            score_row = substrategy_score_map.get(substrategy_name, {})
            chart_html = _build_compare_chart(
                group,
                str(substrategy_name),
                [
                    {"column": "回测净值", "name": f"{substrategy_name}-本地回测", "color": "#0f766e", "width": 2.6},
                    {"column": "实盘净值", "name": f"{substrategy_name}-实盘回测", "color": "#c95c37", "width": 2.6},
                ],
                plotly_state,
                "净值",
                excess_name=f"{substrategy_name}-差异（实盘-回测）(右轴)",
                right_axis_title="超额曲线(实盘-回测)(右轴)",
            )
            chart_stats = _render_stat_grid(pd.DataFrame([score_row])) if score_row else "<div class=\"empty-state\">暂无摘要。</div>"
            substrategy_chart_cards.append(
                "<article class=\"module-card chart-card\">"
                f"<div class=\"card-head\"><div><p class=\"eyebrow\">Substrategy</p><h3>{escape(str(substrategy_name))}</h3></div></div>"
                f"{chart_stats}"
                f"<div class=\"plot-shell plot-shell--embedded\">{chart_html}</div>"
                "</article>"
            )

    ratio_chart_html = ""
    if isinstance(ratio_compare_df, pd.DataFrame) and not ratio_compare_df.empty and "子策略" in ratio_compare_df.columns:
        ratio_chart_html = _build_multi_ratio_chart(ratio_compare_df, plotly_state, chart_height=620)
    else:
        ratio_chart_html = _build_compare_chart(
            ratio_compare_df,
            "仓位比例对比",
            [
                {"column": "回测仓位比例", "name": "回测仓位比例", "color": "#0f766e", "width": 2.8},
                {"column": "实盘仓位比例", "name": "实盘仓位比例", "color": "#c95c37", "width": 2.8},
            ],
            plotly_state,
            "仓位比例",
            excess_name="超额曲线(实盘-回测)(右轴)",
            right_axis_title="超额曲线(实盘-回测)(右轴)",
            chart_height=520,
        )
    ratio_chart_section_html = f"<div class=\"plot-shell\">{ratio_chart_html}</div>"

    factor_table_df = factor_diff_df.drop(
        columns=[
            "回测_spot_当小时币种数量",
            "实盘_spot_当小时币种数量",
            "回测_swap_当小时币种数量",
            "实盘_swap_当小时币种数量",
            "当小时币种池差异明细",
        ],
        errors="ignore",
    )

    selection_table_html, selection_table_config = _render_interactive_table_card(
        "子策略选币差异",
        selection_diff_df,
        "selection-diff-table",
        "搜索时间、子策略或币种...",
        sticky_columns=2,
        empty_text="无差异",
    )
    if selection_table_config is not None:
        table_configs.append(selection_table_config)

    hour_pool_table_html, hour_pool_table_config = _render_interactive_table_card(
        "当小时币种池对比",
        display_hour_pool_df,
        "hour-pool-table",
        "搜索时间或币种池差异...",
        sticky_columns=1,
        empty_text="无差异",
    )
    if hour_pool_table_config is not None:
        table_configs.append(hour_pool_table_config)

    factor_table_html, factor_table_config = _render_interactive_table_card(
        "因子值对比",
        factor_table_df,
        "factor-diff-table",
        "搜索时间、子策略、币种或因子...",
        sticky_columns=4,
        empty_text="无差异",
        highlight_pairs=[
            ("回测_close", "实盘_close"),
            *[
                (column, f"实盘_{str(column).replace('回测_', '', 1)}")
                for column in factor_table_df.columns
                if str(column).startswith("回测_")
                and f"实盘_{str(column).replace('回测_', '', 1)}" in factor_table_df.columns
                and column not in {"回测_close"}
            ],
        ],
    )
    if factor_table_config is not None:
        table_configs.append(factor_table_config)

    fallback_tables_html: list[str] = []
    for name, table in tables.items():
        if name in {"总策略资金曲线对比", "子策略资金曲线对比", "仓位比例对比", "子策略选币差异", "当小时币种池对比", "因子值对比"}:
            continue
        if isinstance(table, pd.DataFrame):
            fallback_tables_html.append(_render_plain_table(table, str(name)))
        else:
            fallback_tables_html.append(
                f"<section class=\"module-card summary-table-card\"><h2>{escape(str(name))}</h2><pre>{escape(str(table))}</pre></section>"
            )

    module_cards_html = "".join(module_cards) if module_cards else "<div class=\"empty-state\">暂无评分明细。</div>"
    substrategy_summary_table_html = (
        _render_plain_table(substrategy_summary_df, "子策略评分概览")
        if isinstance(substrategy_summary_df, pd.DataFrame) and not substrategy_summary_df.empty
        else ""
    )
    substrategy_chart_grid_html = (
        "".join(substrategy_chart_cards) if substrategy_chart_cards else "<div class=\"empty-state\">暂无子策略曲线。</div>"
    )
    selection_summary_table_html = (
        _render_plain_table(selection_summary_df, "子策略选币对比")
        if isinstance(selection_summary_df, pd.DataFrame) and not selection_summary_df.empty
        else ""
    )
    factor_summary_table_html = (
        _render_plain_table(factor_summary_df, "因子值差异表")
        if isinstance(factor_summary_df, pd.DataFrame) and not factor_summary_df.empty
        else ""
    )
    fallback_tables_joined = "".join(fallback_tables_html)
    alerts_section_html = (
        "<section class=\"report-section\" id=\"缺失与告警区\">"
        "<div class=\"module-card\">"
        "<div class=\"card-head\"><div><p class=\"eyebrow\">Alerts</p><h2>缺失与告警区</h2></div></div>"
        f"{_render_stat_grid(alerts)}"
        "</div></section>"
        if alerts
        else ""
    )

    style_block = """
<style>
  :root {
    --bg: #efe6d6;
    --bg-soft: #f8f3ea;
    --ink: #201f24;
    --muted: #665f58;
    --line: rgba(32, 31, 36, 0.12);
    --card: rgba(255, 250, 242, 0.82);
    --shadow: 0 24px 60px rgba(54, 40, 19, 0.12);
    --teal: #0f766e;
    --rust: #c95c37;
    --gold: #a98045;
    --slate: #374151;
    --danger: #a83232;
  }
  * { box-sizing: border-box; }
  html { scroll-behavior: smooth; }
  body {
    margin: 0;
    color: var(--ink);
    background:
      radial-gradient(circle at top left, rgba(169, 128, 69, 0.18), transparent 32%),
      radial-gradient(circle at top right, rgba(15, 118, 110, 0.11), transparent 28%),
      linear-gradient(180deg, #f4ecdd 0%, var(--bg) 46%, #ece2d0 100%);
    font-family: "Avenir Next", "Segoe UI", "PingFang SC", "Hiragino Sans GB", sans-serif;
  }
  body::before {
    content: "";
    position: fixed;
    inset: 0;
    pointer-events: none;
    opacity: 0.18;
    background:
      linear-gradient(transparent 0, transparent calc(100% - 1px), rgba(32,31,36,0.06) 100%),
      repeating-linear-gradient(0deg, transparent 0 38px, rgba(32,31,36,0.035) 38px 39px);
    mix-blend-mode: multiply;
  }
  .page-shell {
    position: relative;
    width: min(1480px, calc(100vw - 40px));
    margin: 0 auto;
    padding: 36px 0 56px;
  }
  .hero {
    display: grid;
    grid-template-columns: minmax(0, 2.6fr) minmax(240px, 320px);
    gap: 22px;
    align-items: stretch;
    margin-bottom: 24px;
  }
  .hero-panel,
  .module-card {
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: 28px;
    box-shadow: var(--shadow);
    backdrop-filter: blur(8px);
    animation: liftIn 480ms ease both;
  }
  .hero-panel {
    padding: 28px 30px;
  }
  .eyebrow {
    margin: 0 0 10px;
    text-transform: uppercase;
    letter-spacing: 0.18em;
    font-size: 11px;
    color: var(--gold);
  }
  .module-card .eyebrow {
    font-size: 13px;
    font-weight: 700;
    letter-spacing: 0.14em;
  }
  h1, h2, h3 {
    margin: 0;
    font-family: "Iowan Old Style", "Palatino Linotype", "Book Antiqua", Georgia, serif;
    font-weight: 700;
    letter-spacing: -0.02em;
  }
  h1 { font-size: clamp(34px, 4vw, 56px); line-height: 1.02; max-width: none; text-wrap: balance; }
  h2 { font-size: 26px; margin-bottom: 14px; }
  h3 { font-size: 22px; }
  .hero-copy { margin: 14px 0 0; max-width: 48ch; color: var(--muted); line-height: 1.65; font-size: 15px; }
  .hero-meta {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    margin-top: 18px;
  }
  .hero-meta span {
    display: inline-flex;
    align-items: center;
    padding: 8px 12px;
    border-radius: 999px;
    background: rgba(255,255,255,0.68);
    border: 1px solid rgba(32,31,36,0.08);
    color: var(--muted);
    font-size: 13px;
  }
  .hero-score {
    display: grid;
    place-items: center;
    padding: 24px;
    position: relative;
    overflow: hidden;
  }
  .hero-score::before {
    content: "";
    position: absolute;
    inset: 18px;
    border-radius: 24px;
    background: linear-gradient(135deg, rgba(255,255,255,0.74), rgba(255,255,255,0.34));
  }
  .score-orbit {
    --score-ratio: 0deg;
    position: relative;
    z-index: 1;
    width: 220px;
    height: 220px;
    border-radius: 50%;
    display: grid;
    place-items: center;
    background:
      conic-gradient(var(--accent, var(--teal)) calc(var(--score) * 3.6deg), rgba(32,31,36,0.08) 0deg);
    padding: 12px;
  }
  .score-orbit::before {
    content: "";
    width: 100%;
    height: 100%;
    border-radius: 50%;
    background: rgba(248, 243, 234, 0.94);
    border: 1px solid rgba(32,31,36,0.08);
  }
  .score-core {
    position: absolute;
    display: grid;
    place-items: center;
    gap: 4px;
    text-align: center;
  }
  .score-core strong { font-size: 48px; font-family: "Iowan Old Style", Georgia, serif; }
  .score-core span { font-size: 13px; color: var(--muted); }
  .grade-low { --accent: var(--teal); }
  .grade-soft { --accent: var(--gold); }
  .grade-mid { --accent: #d97706; }
  .grade-high { --accent: var(--danger); }
  .grade-na { --accent: var(--muted, #9ca3af); }
  .overview-block { padding: 16px; margin-bottom: 24px; }
  .score-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 14px;
  }
  .score-card {
    position: relative;
    padding: 18px;
    border-radius: 22px;
    background: linear-gradient(180deg, rgba(255,255,255,0.82), rgba(255,255,255,0.44));
    border: 1px solid rgba(32,31,36,0.08);
    overflow: hidden;
  }
  .score-card::after {
    content: "";
    position: absolute;
    inset: auto 0 0 0;
    height: 4px;
    background: var(--accent, var(--teal));
  }
  .score-label { margin: 0 0 10px; color: var(--muted); font-size: 13px; }
  .score-number { font-size: 38px; font-family: "Iowan Old Style", Georgia, serif; margin-bottom: 6px; }
  .score-grade { margin: 0 0 10px; font-size: 13px; color: var(--accent, var(--teal)); font-weight: 700; }
  .score-copy { margin: 0; font-size: 13px; line-height: 1.6; color: var(--muted); }
  .report-section { margin-bottom: 24px; }
  .module-card { padding: 18px 20px 20px; }
  .card-head {
    display: flex;
    justify-content: space-between;
    gap: 16px;
    align-items: flex-start;
    margin-bottom: 14px;
  }
  .section-copy { margin: 0; color: var(--muted); line-height: 1.65; }
  .stat-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
    gap: 12px;
    margin-bottom: 16px;
  }
  .stat-chip {
    padding: 12px 14px;
    border-radius: 18px;
    background: rgba(255,255,255,0.64);
    border: 1px solid rgba(32,31,36,0.08);
  }
  .stat-label { display: block; font-size: 12px; color: var(--muted); margin-bottom: 6px; }
  .stat-value { font-size: 15px; }
  .plot-shell {
    overflow: hidden;
    border-radius: 20px;
    background: rgba(255,255,255,0.58);
    border: 1px solid rgba(32,31,36,0.08);
    padding: 8px;
  }
  .plot-shell--embedded .plotly-graph-div {
    min-height: 520px;
  }
  .chart-grid {
    display: grid;
    grid-template-columns: 1fr;
    gap: 16px;
  }
  .controls {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    align-items: center;
  }
  input[type="search"], select {
    appearance: none;
    border: 1px solid rgba(32,31,36,0.12);
    background: rgba(255,255,255,0.82);
    color: var(--ink);
    padding: 10px 12px;
    border-radius: 14px;
    font-size: 13px;
  }
  input[type="search"] { min-width: 260px; }
  .table-wrap {
    overflow: auto;
    border-radius: 18px;
    border: 1px solid rgba(32,31,36,0.08);
    background: rgba(255,255,255,0.68);
  }
  .compact-wrap { max-height: 420px; }
  .report-table {
    width: 100%;
    border-collapse: separate;
    border-spacing: 0;
    font-size: 12px;
  }
  .report-table thead th {
    position: sticky;
    top: 0;
    z-index: 3;
    background: #f9f3e8;
    cursor: pointer;
    white-space: nowrap;
  }
  .report-table th,
  .report-table td {
    padding: 10px 12px;
    text-align: left;
    border-bottom: 1px solid rgba(32,31,36,0.08);
    vertical-align: top;
  }
  .report-table tbody tr:nth-child(odd) { background: rgba(255,255,255,0.52); }
  .report-table tbody tr:hover { background: rgba(15,118,110,0.08); }
  .report-table td.diff-cell {
    color: #9f1d1d;
    font-weight: 700;
    background: rgba(159, 29, 29, 0.07);
  }
  .sticky-col {
    position: sticky;
    background: #f9f3e8;
    z-index: 2;
    box-shadow: 1px 0 0 rgba(32,31,36,0.08), 10px 0 18px rgba(32,31,36,0.06);
  }
  .table-footer {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    margin-top: 14px;
  }
  .page-info { color: var(--muted); font-size: 12px; }
  .page-controls { display: flex; gap: 8px; }
  .page-button {
    border: 1px solid rgba(32,31,36,0.12);
    background: rgba(255,255,255,0.82);
    border-radius: 999px;
    padding: 9px 14px;
    cursor: pointer;
  }
  .page-button:disabled { opacity: 0.5; cursor: not-allowed; }
  .summary-table-card { margin-top: 18px; }
  .empty-state {
    padding: 26px 18px;
    text-align: center;
    color: var(--muted);
    border: 1px dashed rgba(32,31,36,0.18);
    border-radius: 18px;
    background: rgba(255,255,255,0.52);
  }
  .alert-list {
    margin: 0;
    padding-left: 18px;
    color: var(--muted);
    line-height: 1.7;
  }
  .alert-list li + li { margin-top: 8px; }
  @keyframes liftIn {
    from { opacity: 0; transform: translateY(16px); }
    to { opacity: 1; transform: translateY(0); }
  }
  @media (max-width: 980px) {
    .hero { grid-template-columns: 1fr; }
    .score-orbit { width: 180px; height: 180px; }
    input[type="search"] { min-width: 100%; }
    .chart-grid { grid-template-columns: 1fr; }
  }
</style>
"""

    interactive_script = f"""
<script>
  const tableConfigs = {json.dumps(table_configs, ensure_ascii=False)};

  const parseCell = (value) => {{
    const text = value.trim();
    if (!text) {{
      return {{ type: "empty", value: "" }};
    }}

    const looksLikeDate = /\\d{{4}}-\\d{{2}}-\\d{{2}}/.test(text);
    const parsedDate = Date.parse(text);
    if (looksLikeDate && Number.isFinite(parsedDate)) {{
      return {{ type: "date", value: parsedDate }};
    }}

    const numericText = text.replace(/,/g, "");
    if (/^-?\\d+(\\.\\d+)?$/.test(numericText)) {{
      return {{ type: "number", value: Number(numericText) }};
    }}

    return {{ type: "string", value: text.toLowerCase() }};
  }};

  const compareValues = (a, b) => {{
    if (a.type === b.type) {{
      if (a.value < b.value) return -1;
      if (a.value > b.value) return 1;
      return 0;
    }}
    return String(a.value).localeCompare(String(b.value));
  }};

  const applyStickyColumns = (tableId, stickyCount) => {{
    const table = document.getElementById(tableId);
    if (!table) {{
      return;
    }}
    const headerCells = Array.from(table.querySelectorAll("thead th"));
    if (headerCells.length === 0) {{
      return;
    }}
    const offsets = [];
    let currentLeft = 0;
    for (let i = 0; i < Math.min(stickyCount, headerCells.length); i += 1) {{
      offsets.push(currentLeft);
      currentLeft += headerCells[i].getBoundingClientRect().width;
    }}
    const rows = Array.from(table.querySelectorAll("tr"));
    rows.forEach((row) => {{
      const cells = Array.from(row.children);
      for (let i = 0; i < Math.min(stickyCount, cells.length); i += 1) {{
        cells[i].classList.add("sticky-col");
        cells[i].style.left = `${{offsets[i]}}px`;
        const isHeaderCell = row.parentElement && row.parentElement.tagName === "THEAD";
        cells[i].style.zIndex = `${{(isHeaderCell ? 300 : 200) + i}}`;
      }}
    }});
  }};

  const setupTable = (config) => {{
    const table = document.getElementById(config.tableId);
    if (!table) {{
      return;
    }}
    const search = document.getElementById(config.searchId);
    const pageSizeSelect = document.getElementById(config.pageSizeId);
    const pageInfo = document.getElementById(config.pageInfoId);
    const prevButton = document.getElementById(config.prevId);
    const nextButton = document.getElementById(config.nextId);
    const scrollContainer = table.closest(config.scrollSelector);
    const tbody = table.querySelector("tbody");
    const headers = Array.from(table.querySelectorAll("thead th"));
    const rows = Array.from(tbody.querySelectorAll("tr"));
    let currentPage = 1;
    let pageSize = Number(pageSizeSelect.value);
    let sortIndex = null;
    let sortDir = null;

    const scrollToTop = () => {{
      if (scrollContainer) {{
        scrollContainer.scrollTo({{ top: 0, behavior: "smooth" }});
      }}
    }};

    const applySorting = (filteredRows) => {{
      if (sortIndex === null) {{
        return filteredRows;
      }}
      const sorted = [...filteredRows];
      sorted.sort((rowA, rowB) => {{
        const parsedA = parseCell(rowA.children[sortIndex]?.textContent ?? "");
        const parsedB = parseCell(rowB.children[sortIndex]?.textContent ?? "");
        const result = compareValues(parsedA, parsedB);
        return sortDir === "asc" ? result : -result;
      }});
      return sorted;
    }};

    const render = () => {{
      const query = search.value.trim().toLowerCase();
      const filteredRows = rows.filter((row) => row.textContent.toLowerCase().includes(query));
      const sortedRows = applySorting(filteredRows);
      const totalRows = sortedRows.length;
      const totalPages = Math.max(1, Math.ceil(totalRows / pageSize));
      currentPage = Math.min(currentPage, totalPages);

      const startIndex = (currentPage - 1) * pageSize;
      const endIndex = Math.min(startIndex + pageSize, totalRows);
      // 只把当前页的行挂回 tbody；其余行留在 rows 缓存里保持脱离 DOM 状态。
      // 这样 applyStickyColumns 只会遍历当前页的 tr，而不是表格里全部几千上万行。
      const pageFragment = document.createDocumentFragment();
      sortedRows.slice(startIndex, endIndex).forEach((row) => {{
        row.style.display = "";
        pageFragment.appendChild(row);
      }});
      tbody.replaceChildren(pageFragment);

      pageInfo.textContent = totalRows
        ? `显示 ${{startIndex + 1}}-${{endIndex}} / 总计 ${{totalRows}} 行`
        : "显示 0-0 / 总计 0 行";
      prevButton.disabled = currentPage <= 1;
      nextButton.disabled = currentPage >= totalPages;

      if (config.stickyColumns && config.stickyColumns > 0) {{
        applyStickyColumns(config.tableId, config.stickyColumns);
      }}
    }};

    headers.forEach((header, index) => {{
      header.addEventListener("click", () => {{
        const currentDir = header.dataset.sortDir === "asc" ? "desc" : "asc";
        headers.forEach((cell) => {{
          cell.dataset.sortDir = "";
          const marker = cell.querySelector(".sort-indicator");
          if (marker) marker.remove();
        }});
        header.dataset.sortDir = currentDir;
        const indicator = document.createElement("span");
        indicator.className = "sort-indicator";
        indicator.textContent = currentDir === "asc" ? " ▲" : " ▼";
        header.appendChild(indicator);
        sortIndex = index;
        sortDir = currentDir;
        currentPage = 1;
        render();
        scrollToTop();
      }});
    }});

    search.addEventListener("input", () => {{
      currentPage = 1;
      render();
      scrollToTop();
    }});
    pageSizeSelect.addEventListener("change", () => {{
      pageSize = Number(pageSizeSelect.value);
      currentPage = 1;
      render();
      scrollToTop();
    }});
    prevButton.addEventListener("click", () => {{
      if (currentPage > 1) {{
        currentPage -= 1;
        render();
        scrollToTop();
      }}
    }});
    nextButton.addEventListener("click", () => {{
      currentPage += 1;
      render();
      scrollToTop();
    }});

    render();
  }};

  tableConfigs.forEach((config) => setupTable(config));
  window.addEventListener("resize", () => {{
    tableConfigs.forEach((config) => {{
      if (config.stickyColumns && config.stickyColumns > 0) {{
        applyStickyColumns(config.tableId, config.stickyColumns);
      }}
    }});
  }});
</script>
"""

    body_html = (
        "<div class=\"page-shell\">"
        "<header class=\"hero\">"
        "<section class=\"hero-panel\">"
        "<p class=\"eyebrow\">Coin Compare Report</p>"
        "<h1>选币回测实盘对比报告</h1>"
        f"<p class=\"hero-copy\">{escape(summary_text or '用于快速判断回测与实盘在曲线、仓位与选币结果上的一致性。')}</p>"
        f"<div class=\"hero-meta\">{''.join(hero_meta_items)}</div>"
        "</section>"
        f"<section class=\"hero-panel hero-score {grade_class}\">"
        f"<div class=\"score-orbit\" style=\"--score:{score or 0};\">"
        "<div class=\"score-core\">"
        f"<strong>{escape(_format_display_value(score or 0.0))}</strong>"
        f"<span>{escape(grade or '未评级')}</span>"
        "</div></div></section></header>"
        "<section class=\"module-card overview-block\">"
        "<div class=\"card-head\"><div><p class=\"eyebrow\">Overview</p><h2>总览</h2></div></div>"
        f"<div class=\"score-grid\">{module_cards_html}</div>"
        "</section>"
        "<section class=\"report-section\" id=\"总策略资金曲线对比\">"
        "<div class=\"module-card\">"
        "<div class=\"card-head\"><div><p class=\"eyebrow\">Module 1</p><h2>总策略资金曲线对比</h2></div></div>"
        f"{_render_stat_grid(total_summary_display_df)}"
        f"{total_chart_note}"
        f"<div class=\"plot-shell\">{total_chart_html}</div>"
        "</div></section>"
        "<section class=\"report-section\" id=\"子策略资金曲线对比\">"
        "<div class=\"module-card\">"
        "<div class=\"card-head\"><div><p class=\"eyebrow\">Module 2</p><h2>子策略资金曲线对比</h2></div></div>"
        f"{substrategy_summary_table_html}"
        f"<div class=\"chart-grid\">{substrategy_chart_grid_html}</div>"
        "</div></section>"
        "<section class=\"report-section\" id=\"仓位比例对比\">"
        "<div class=\"module-card\">"
        "<div class=\"card-head\"><div><p class=\"eyebrow\">Module 3</p><h2>仓位比例对比</h2></div></div>"
        f"{_render_stat_grid(ratio_summary_df)}"
        f"{ratio_chart_section_html}"
        "</div></section>"
        "<section class=\"report-section\" id=\"子策略选币对比\">"
        f"{selection_summary_table_html}"
        f"{selection_table_html}"
        "</section>"
        "<section class=\"report-section\" id=\"当小时币种池对比\">"
        f"{_render_plain_table(display_hour_pool_summary_df, '当小时币种池对比') if isinstance(display_hour_pool_summary_df, pd.DataFrame) and not display_hour_pool_summary_df.empty else ''}"
        f"{hour_pool_table_html}"
        "</section>"
        "<section class=\"report-section\" id=\"因子值差异表\">"
        f"{factor_summary_table_html}"
        f"{factor_table_html}"
        "</section>"
        f"{alerts_section_html}"
        f"{fallback_tables_joined}"
        "</div>"
    )

    return (
        "<!doctype html><html lang=\"zh-CN\"><head>"
        "<meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        "<title>选币回测实盘对比报告</title>"
        f"{style_block}"
        "</head><body>"
        f"{body_html}"
        f"{interactive_script}"
        "</body></html>"
    )


def write_outputs(report_payload: dict, output_dir: Path, save_detail_csv: bool) -> None:
    """写出 HTML 报告与可选 CSV 明细。

    Args:
        report_payload: 报告数据载荷。
        output_dir: 输出目录。
        save_detail_csv: 是否导出表格为 CSV。
    """

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "选币回测实盘对比报告.html").write_text(render_html(report_payload), encoding="utf-8")
    _write_web_json_slices(report_payload, output_dir)
    if not save_detail_csv:
        return

    tables = report_payload.get("tables", {}) or {}
    for name, table in tables.items():
        if isinstance(table, pd.DataFrame):
            safe_name = _safe_output_stem(name)
            table.to_csv(output_dir / f"{safe_name}.csv", index=False, encoding="utf-8-sig")


def _to_hour_time(series: pd.Series) -> pd.Series:
    """保留兼容性的旧接口：统一时区后再向下取整到小时。

    Args:
        series: 原始时间列，允许字符串、朴素时间或带时区时间。

    Returns:
        去掉时区并向下取整到小时的时间序列。
    """

    return _to_naive_time(series).dt.floor("h")


def _read_table_file(path: Path) -> pd.DataFrame:
    """按后缀读取 CSV、pickle 或 parquet 表格。

    Args:
        path: 文件路径。

    Returns:
        读取后的 DataFrame。
    """

    if path.suffix == ".csv":
        return read_csv_auto(path)
    if path.suffix == ".pkl":
        return pd.read_pickle(path)
    if path.suffix == ".parquet":
        return pd.read_parquet(path)
    raise ValueError(f"不支持的表格文件类型: {path}")


CACHE_TABLE_SUFFIXES: tuple[str, ...] = (".parquet", ".pkl")


def _resolve_cache_file(cache_dir: Path, basename: str) -> Path | None:
    """在 cache 目录下按优先顺序查找同名的 parquet / pkl 文件。

    Args:
        cache_dir: cache 目录。
        basename: 不含扩展名的文件名。

    Returns:
        命中的文件路径；均不存在时返回 None。
    """

    for suffix in CACHE_TABLE_SUFFIXES:
        candidate = cache_dir / f"{basename}{suffix}"
        if candidate.exists():
            return candidate
    return None


def _read_cache_table(path: Path) -> pd.DataFrame:
    """读取 cache 目录中的 parquet / pkl 表格，统一返回 DataFrame。"""

    if path.suffix == ".parquet":
        return pd.read_parquet(path)
    return pd.read_pickle(path)


def _read_cache_factor_series(path: Path, factor_name: str) -> pd.Series:
    """读取因子文件，统一返回 Series。

    兼容两种落盘格式：
    - 旧版 pickle 直接存 Series；
    - feat/polars 版本 parquet 存为单列 DataFrame。
    """

    if path.suffix == ".parquet":
        df = pd.read_parquet(path)
        if factor_name in df.columns:
            series = df[factor_name]
        elif df.shape[1] == 1:
            series = df.iloc[:, 0]
        else:
            raise ValueError(
                f"因子 parquet 文件列不匹配: {path}，期望列 {factor_name}，实际列 {list(df.columns)}"
            )
        series = series.copy()
        series.name = factor_name
        return series
    series = pd.read_pickle(path)
    if isinstance(series, pd.DataFrame):
        if factor_name in series.columns:
            series = series[factor_name]
        elif series.shape[1] == 1:
            series = series.iloc[:, 0]
        series = series.copy()
        series.name = factor_name
    return series


def _prepare_backtest_curve_frame(path: Path, out_col: str) -> pd.DataFrame:
    """把回测资金曲线文件标准化成统一列。

    Args:
        path: 回测曲线文件路径。
        out_col: 输出净值列名。

    Returns:
        包含 `candle_begin_time` 与 `out_col` 的标准化曲线表。
    """

    df = _read_table_file(path).copy()
    time_col = "candle_begin_time" if "candle_begin_time" in df.columns else _resolve_time_column(df)
    df["candle_begin_time"] = _to_naive_time(df[time_col])

    value_col = None
    for candidate in ("回测净值", "净值", "equity", "close"):
        if candidate in df.columns:
            value_col = candidate
            break
    if value_col is None:
        raise ValueError(f"资金曲线缺少净值列: {path}")

    df[out_col] = df[value_col].astype(float)
    first_value = df[out_col].iloc[0]
    if first_value != 0:
        df[out_col] = df[out_col] / first_value
    return df[["candle_begin_time", out_col]].drop_duplicates("candle_begin_time")


def _load_live_equity_events(account_dir: Path, utc_offset: int) -> pd.DataFrame:
    """读取并拼接实盘账户净值与资金划转事件。

    Args:
        account_dir: 账户信息目录。
        utc_offset: 实盘账户资金数据的本地时差，用于修正到 UTC0。

    Returns:
        包含 `time`、`账户总净值`、`type` 的事件表。
    """

    equity_path = account_dir / "equity.csv"
    transfer_path = account_dir / "transfer.csv"

    equity_df = read_csv_auto(equity_path)
    equity_df = equity_df.copy()
    equity_df["type"] = "log"
    keep_columns = ["time", "账户总净值", "type"]
    missing_columns = [col for col in ["time", "账户总净值"] if col not in equity_df.columns]
    if missing_columns:
        raise ValueError(f"equity.csv 缺少必要列 {missing_columns}，文件: {equity_path}，可用列: {list(equity_df.columns)}")
    equity_df["time"] = _shift_live_account_time(equity_df["time"], utc_offset)
    event_frames = [equity_df[keep_columns]]

    if transfer_path.exists():
        transfer_df = read_csv_auto(transfer_path)
        if not transfer_df.empty:
            transfer_df = transfer_df.copy()
            transfer_df["time"] = _shift_live_account_time(transfer_df["time"], utc_offset)
            event_frames.append(transfer_df[keep_columns])

    return pd.concat(event_frames, ignore_index=True).sort_values("time").reset_index(drop=True)


def _filter_frame_to_common_times(df: pd.DataFrame, time_col: str, common_times: pd.DatetimeIndex) -> pd.DataFrame:
    """按统一共同时间集合裁剪数据表。"""

    if df.empty:
        return df.copy()
    if len(common_times) == 0:
        return df.iloc[0:0].copy()

    result = df.copy()
    result[time_col] = pd.to_datetime(result[time_col])
    return result[result[time_col].isin(set(common_times))].sort_values(time_col).reset_index(drop=True)


def _count_unique_time_points(df: pd.DataFrame, time_col: str) -> int:
    """统计表中唯一时间点数量。"""

    if df.empty or time_col not in df.columns:
        return 0
    return int(pd.to_datetime(df[time_col], errors="coerce").dropna().nunique())


def _resolve_effective_common_times(
    base_times: pd.DatetimeIndex,
    frames: list[tuple[pd.DataFrame, str]],
) -> pd.DatetimeIndex:
    """把初始共同时间与已成功对齐的执行模块时间窗口再取一次交集。"""

    if len(base_times) == 0:
        return pd.DatetimeIndex([])

    common_set = set(pd.to_datetime(base_times))
    for df, time_col in frames:
        if df.empty or time_col not in df.columns:
            continue
        common_set &= set(pd.to_datetime(df[time_col]).dropna())
    return pd.DatetimeIndex(sorted(common_set))


def _shift_curve_time_labels(df: pd.DataFrame, time_col: str, lag_hours: int) -> pd.DataFrame:
    """把曲线时间标签整体平移指定小时。"""

    if df.empty or lag_hours == 0:
        return df.copy()
    result = df.copy()
    result[time_col] = pd.to_datetime(result[time_col]) - pd.Timedelta(hours=lag_hours)
    return result


def _infer_side_minute_offset(
    side_name: str,
    sources: list[tuple[str, Path]],
) -> int:
    """从一侧多份策略数据中推导唯一分钟偏移。"""

    offsets: dict[str, int] = {}
    for label, path in sources:
        if not path.exists():
            continue
        df = read_csv_auto(path)
        if df.empty:
            # 某些子策略可能整段回测未选出任何币，选币结果仅含表头；跳过该来源。
            continue
        time_col = _resolve_ratio_time_column(df, path) if path.name == "仓位比例.csv" else _resolve_time_column(df)
        offsets[label] = _infer_fixed_minute_offset(df[time_col], f"{side_name}{label}")

    if not offsets:
        raise ValueError(f"{side_name}侧缺少可用于判断分钟偏移的数据。")

    unique_offsets = sorted(set(offsets.values()))
    if len(unique_offsets) != 1:
        detail = "；".join(f"{label}: {offset}" for label, offset in offsets.items())
        raise ValueError(f"{side_name}侧分钟偏移不一致: {detail}")
    return unique_offsets[0]


def _resolve_compare_minute_offsets(context: CompareContext) -> tuple[int, int]:
    """解析回测/实盘策略侧的分钟偏移，并在不一致时直接报错。"""

    total_backtest_path = _first_existing_path(
        [
            context.project_root / "data" / "仓位管理回测结果" / context.strategy_pool_dir.name / "资金曲线.csv",
            context.strategy_pool_dir / "equity.csv",
        ]
    )
    backtest_sources: list[tuple[str, Path]] = []
    if total_backtest_path is not None:
        backtest_sources.append(("总策略资金曲线", total_backtest_path))
    live_sources: list[tuple[str, Path]] = []

    for strategy_dir in sorted(path for path in context.strategy_pool_dir.iterdir() if path.is_dir()):
        backtest_sources.extend(
            [
                (f"{strategy_dir.name}-资金曲线", strategy_dir / "资金曲线.csv"),
                (f"{strategy_dir.name}-选币结果", strategy_dir / "选币结果.csv"),
            ]
        )
        live_strategy_dir = context.live_pool_dir / strategy_dir.name
        live_sources.extend(
            [
                (f"{strategy_dir.name}-资金曲线", live_strategy_dir / "资金曲线.csv"),
                (f"{strategy_dir.name}-选币结果", live_strategy_dir / "选币结果.csv"),
            ]
        )

    backtest_sources.append(("仓位比例", context.strategy_pool_dir / "仓位比例.csv"))
    live_sources.append(("仓位比例", context.live_pool_dir / "仓位比例.csv"))

    backtest_offset = _infer_side_minute_offset("回测", backtest_sources)
    live_offset = _infer_side_minute_offset("实盘", live_sources)
    if backtest_offset != live_offset:
        raise ValueError(
            f"回测与实盘分钟偏移不一致，无法对比。回测: {backtest_offset} 分钟；实盘: {live_offset} 分钟。"
        )
    return backtest_offset, live_offset


def _load_selection_inputs(
    context: CompareContext,
) -> tuple[list[tuple[str, str, pd.DataFrame, pd.DataFrame]], list[str]]:
    """加载全部子策略的回测/实盘选币输入。"""

    alerts: list[str] = []
    inputs: list[tuple[str, str, pd.DataFrame, pd.DataFrame]] = []
    for strategy_dir in sorted(path for path in context.strategy_pool_dir.iterdir() if path.is_dir()):
        backtest_path = strategy_dir / "选币结果.csv"
        live_path = context.live_pool_dir / strategy_dir.name / "选币结果.csv"
        if not backtest_path.exists() or not live_path.exists():
            alerts.append(f"子策略 {strategy_dir.name} 缺少选币结果文件，已跳过。")
            continue

        backtest_df = read_csv_auto(backtest_path)
        live_df = read_csv_auto(live_path)
        strategy_filter_values = _resolve_substrategy_filter_values(backtest_df, live_df, strategy_dir.name)
        for strategy_filter_value in strategy_filter_values:
            display_name = strategy_dir.name if strategy_filter_value == strategy_dir.name else f"{strategy_dir.name} | {strategy_filter_value}"
            inputs.append((display_name, strategy_filter_value, backtest_df, live_df))
    return inputs, alerts


def _resolve_global_common_selection_times(
    selection_inputs: list[tuple[str, str, pd.DataFrame, pd.DataFrame]],
) -> tuple[pd.DatetimeIndex, list[tuple[str, str, pd.DataFrame, pd.DataFrame]], list[str]]:
    """求有效子策略的共同时间窗口连续重叠区间，跳过回测与实盘无交集的子策略。

    Returns:
        三元组：
        - 有效子策略的连续重叠时间窗口。
        - 过滤后仍有效的子策略输入列表。
        - 被跳过的子策略告警列表。
    """

    alerts: list[str] = []
    if not selection_inputs:
        return pd.DatetimeIndex([]), [], alerts

    # 第一步：先得到每个子策略自身的 common_range，跳过双边无交集的子策略。
    per_strategy: list[tuple[str, str, pd.DataFrame, pd.DataFrame, pd.Timestamp, pd.Timestamp]] = []
    for display_name, strategy_filter_value, backtest_df, live_df in selection_inputs:
        backtest = _filter_substrategy_rows(backtest_df, strategy_filter_value)
        live = _filter_substrategy_rows(live_df, strategy_filter_value)
        backtest_times = sorted(
            set(_to_naive_time(backtest[_resolve_time_column(backtest if not backtest.empty else backtest_df)]).dropna())
        )
        live_times = sorted(
            set(_to_naive_time(live[_resolve_time_column(live if not live.empty else live_df)]).dropna())
        )
        common_times = sorted(set(backtest_times) & set(live_times))
        if not common_times:
            alerts.append(f"子策略 {display_name} 的回测与实盘选币时间无交集，已跳过该子策略。")
            continue
        per_strategy.append(
            (display_name, strategy_filter_value, backtest_df, live_df, common_times[0], common_times[-1])
        )

    # 第二步：剔除与其他子策略均无时间窗重叠的子策略，避免一个孤立窗口让全局交集判空。
    # 重叠定义：两个闭区间 [a_s,a_e] 与 [b_s,b_e] 相交 ⇔ max(a_s,b_s) <= min(a_e,b_e)。
    kept = list(per_strategy)
    while len(kept) > 1:
        isolated_indices: list[int] = []
        for i, (_, _, _, _, s_i, e_i) in enumerate(kept):
            has_overlap = any(
                max(s_i, s_j) <= min(e_i, e_j)
                for j, (_, _, _, _, s_j, e_j) in enumerate(kept)
                if j != i
            )
            if not has_overlap:
                isolated_indices.append(i)
        if not isolated_indices:
            break
        for i in sorted(isolated_indices, reverse=True):
            dn, _, _, _, s_i, e_i = kept[i]
            alerts.append(
                f"子策略 {dn} 的共同时间窗 [{s_i} .. {e_i}] 与其他子策略均无重叠，已跳过该子策略。"
            )
            kept.pop(i)

    valid_inputs = [(dn, fv, bt, lv) for dn, fv, bt, lv, _, _ in kept]

    if not kept:
        return pd.DatetimeIndex([]), valid_inputs, alerts
    overlap_start = max(s for _, _, _, _, s, _ in kept)
    overlap_end = min(e for _, _, _, _, _, e in kept)
    if overlap_start > overlap_end:
        # 剩余子策略仍分裂成互不相交的时间簇（迭代剔除无法摘干净），全局交集为空。
        # 不自动挑主簇，但必须把每个子策略的 common_range 列出来，让用户能定位。
        per_range_detail = "；".join(
            f"{dn} [{s} .. {e}]" for dn, _, _, _, s, e in kept
        )
        alerts.append(
            "全局共同时间窗为空：各子策略的时间窗分散成互斥簇，无法取统一交集。"
            f"各子策略 common_range：{per_range_detail}。"
        )
        return pd.DatetimeIndex([]), valid_inputs, alerts
    return pd.date_range(overlap_start, overlap_end, freq="h"), valid_inputs, alerts


def _load_total_curve_compare(
    context: CompareContext,
    common_times: pd.DatetimeIndex,
    utc_offset: int,
    live_minute_offset: int | None = None,
) -> tuple[pd.DataFrame, list[str]]:
    """构造总策略回测/实盘曲线对比表。

    Args:
        context: 已解析的目录上下文。

    Returns:
        二元组：
        - 对齐后的总策略曲线表。
        - 本模块产生的告警列表。
    """

    alerts: list[str] = []
    live_events = _load_live_equity_events(context.account_dir, utc_offset)
    live_curve = build_live_equity_frame(live_events, target_minute_offset=live_minute_offset).rename(columns={"time": "candle_begin_time"})
    if live_minute_offset is None:
        live_curve = _shift_curve_time_labels(live_curve, "candle_begin_time", ACCOUNT_EQUITY_LAG_HOURS)

    total_curve_candidates = [
        context.project_root / "data" / "仓位管理回测结果" / context.strategy_pool_dir.name / "资金曲线.csv",
        context.strategy_pool_dir / "equity.csv",
    ]
    backtest_total_path = _first_existing_path(total_curve_candidates)
    if backtest_total_path is None:
        alerts.append(
            "缺少总策略回测曲线文件，优先路径: "
            f"{_project_relative_path(total_curve_candidates[0], context.project_root)}。"
        )
        return pd.DataFrame(), alerts
    backtest_curve = _prepare_backtest_curve_frame(backtest_total_path, "回测净值")

    aligned = align_equity_frames(
        backtest_curve,
        live_curve[["candle_begin_time", "实盘净值", "净值法参考净值"]],
        time_col="candle_begin_time",
    )
    aligned = _filter_frame_to_common_times(aligned, "candle_begin_time", common_times)
    aligned = _renormalize_curve_columns(aligned, ["回测净值", "实盘净值", "净值法参考净值"])
    compare_col = "净值法参考净值" if aligned["净值法参考净值"].notna().any() else "实盘净值"
    aligned["基金净值法实盘净值"] = aligned[compare_col]
    aligned["原始实盘净值"] = aligned["实盘净值"]
    aligned = build_excess_curve(aligned, "基金净值法实盘净值", "回测净值", "超额曲线")
    aligned = aligned.drop(columns=["实盘净值", "净值法参考净值"], errors="ignore")
    ordered_columns = [
        "candle_begin_time",
        "回测净值",
        "基金净值法实盘净值",
        "原始实盘净值",
        "超额曲线",
    ]
    return aligned[ordered_columns].reset_index(drop=True), alerts


def _load_substrategy_curve_compare(
    context: CompareContext,
    common_times: pd.DatetimeIndex,
) -> tuple[pd.DataFrame, list[str]]:
    """构造所有子策略的曲线对比明细。

    Args:
        context: 已解析的目录上下文。

    Returns:
        二元组：
        - 所有子策略拼接后的曲线对比表。
        - 本模块产生的告警列表。
    """

    rows: list[pd.DataFrame] = []
    alerts: list[str] = []

    for strategy_dir in sorted(path for path in context.strategy_pool_dir.iterdir() if path.is_dir()):
        backtest_path = strategy_dir / "资金曲线.csv"
        live_path = context.live_pool_dir / strategy_dir.name / "资金曲线.csv"
        if not backtest_path.exists() or not live_path.exists():
            alerts.append(f"子策略 {strategy_dir.name} 缺少曲线文件，已跳过。")
            continue

        backtest_curve = _prepare_backtest_curve_frame(backtest_path, "回测净值")
        live_curve = _prepare_backtest_curve_frame(live_path, "实盘净值")
        aligned = align_equity_frames(backtest_curve, live_curve, time_col="candle_begin_time")
        aligned = _filter_frame_to_common_times(aligned, "candle_begin_time", common_times)
        aligned = _renormalize_curve_columns(aligned, ["回测净值", "实盘净值"])
        aligned = build_excess_curve(aligned, "实盘净值", "回测净值", "超额曲线")
        aligned.insert(0, "子策略", strategy_dir.name)
        rows.append(aligned)

    if not rows:
        return pd.DataFrame(columns=["子策略", "candle_begin_time", "回测净值", "实盘净值", "超额曲线"]), alerts
    return pd.concat(rows, ignore_index=True), alerts


def _resolve_ratio_time_column(df: pd.DataFrame, path: Path) -> str:
    """解析仓位比例文件中的时间列。"""

    if "candle_begin_time" in df.columns:
        return "candle_begin_time"
    if "Unnamed: 0" in df.columns:
        return "Unnamed: 0"
    raise ValueError(f"仓位比例文件缺少时间列: {path}，可用列: {list(df.columns)}")



def _load_ratio_frame_by_strategy(path: Path, value_name: str, strategy_names: list[str]) -> tuple[pd.DataFrame, list[str]]:
    """按数值列顺序把仓位比例映射到排序后的子策略。"""

    df = read_csv_auto(path).copy()
    time_col = _resolve_ratio_time_column(df, path)
    value_columns = [column for column in df.columns if column != time_col]
    if not value_columns:
        raise ValueError(f"仓位比例文件缺少数值列: {path}，可用列: {list(df.columns)}")

    alerts: list[str] = []
    if len(value_columns) < len(strategy_names):
        alerts.append(f"{value_name}列数({len(value_columns)})少于子策略数量({len(strategy_names)})。")
    elif len(value_columns) > len(strategy_names):
        alerts.append(f"{value_name}列数({len(value_columns)})多于子策略数量({len(strategy_names)})。")

    rows: list[pd.DataFrame] = []
    for index, strategy_name in enumerate(strategy_names):
        if index >= len(value_columns):
            break
        rows.append(
            pd.DataFrame(
                {
                    "子策略": strategy_name,
                    "candle_begin_time": _to_naive_time(df[time_col]),
                    value_name: pd.to_numeric(df[value_columns[index]], errors="coerce").round(RATIO_DECIMALS),
                }
            ).dropna(subset=[value_name])
        )
    if not rows:
        return pd.DataFrame(columns=["子策略", "candle_begin_time", value_name]), alerts
    return pd.concat(rows, ignore_index=True).drop_duplicates(["子策略", "candle_begin_time"]), alerts



def _load_backtest_ratio_frame(path: Path) -> pd.DataFrame:
    """读取回测总仓位比例文件。"""

    df, _ = _load_ratio_frame_by_strategy(path, "回测仓位比例", ["总仓位"])
    return df[["candle_begin_time", "回测仓位比例"]]



def _load_live_ratio_frame(context: CompareContext) -> tuple[pd.DataFrame, list[str]]:
    """读取实盘总仓位比例文件。"""

    alerts: list[str] = []
    ratio_path = context.live_pool_dir / "仓位比例.csv"
    if not ratio_path.exists():
        alerts.append("缺少实盘仓位比例文件。")
        return pd.DataFrame(columns=["candle_begin_time", "实盘仓位比例"]), alerts

    try:
        df, ratio_alerts = _load_ratio_frame_by_strategy(ratio_path, "实盘仓位比例", ["总仓位"])
    except ValueError as exc:
        alerts.append(str(exc).replace("仓位比例文件", "实盘仓位比例文件", 1))
        return pd.DataFrame(columns=["candle_begin_time", "实盘仓位比例"]), alerts
    alerts.extend(ratio_alerts)
    return df[["candle_begin_time", "实盘仓位比例"]], alerts


def _load_ratio_compare(
    context: CompareContext,
    common_times: pd.DatetimeIndex,
) -> tuple[pd.DataFrame, list[str]]:
    """构造按子策略展开的仓位比例对比表。"""

    alerts: list[str] = []
    ratio_path = context.strategy_pool_dir / "仓位比例.csv"
    if not ratio_path.exists():
        alerts.append("缺少回测仓位比例文件。")
        return pd.DataFrame(), alerts

    strategy_names = sorted(path.name for path in context.strategy_pool_dir.iterdir() if path.is_dir())
    try:
        backtest_ratio, backtest_ratio_alerts = _load_ratio_frame_by_strategy(ratio_path, "回测仓位比例", strategy_names)
    except ValueError as exc:
        alerts.append(str(exc))
        return pd.DataFrame(), alerts
    alerts.extend(backtest_ratio_alerts)

    live_ratio_path = context.live_pool_dir / "仓位比例.csv"
    if not live_ratio_path.exists():
        alerts.append("缺少实盘仓位比例文件。")
        return pd.DataFrame(), alerts
    try:
        live_ratio, live_ratio_alerts = _load_ratio_frame_by_strategy(live_ratio_path, "实盘仓位比例", strategy_names)
    except ValueError as exc:
        alerts.append(str(exc).replace("仓位比例文件", "实盘仓位比例文件", 1))
        return pd.DataFrame(), alerts
    alerts.extend(live_ratio_alerts)

    rows: list[pd.DataFrame] = []
    for strategy_name in strategy_names:
        backtest_group = backtest_ratio[backtest_ratio["子策略"] == strategy_name][["candle_begin_time", "回测仓位比例"]]
        live_group = live_ratio[live_ratio["子策略"] == strategy_name][["candle_begin_time", "实盘仓位比例"]]
        if backtest_group.empty or live_group.empty:
            continue
        aligned = align_equity_frames(backtest_group, live_group, time_col="candle_begin_time")
        aligned = _filter_frame_to_common_times(aligned, "candle_begin_time", common_times)
        if aligned.empty:
            continue
        aligned = build_excess_curve(aligned, "实盘仓位比例", "回测仓位比例", "超额曲线")
        aligned[["回测仓位比例", "实盘仓位比例", "超额曲线"]] = aligned[
            ["回测仓位比例", "实盘仓位比例", "超额曲线"]
        ].round(RATIO_DECIMALS)
        aligned.insert(0, "子策略", strategy_name)
        rows.append(aligned)

    if not rows:
        return pd.DataFrame(columns=["子策略", "candle_begin_time", "回测仓位比例", "实盘仓位比例", "超额曲线"]), alerts
    return pd.concat(rows, ignore_index=True).reset_index(drop=True), alerts


def _count_diff_symbols(text: object) -> int:
    """统计 `BTCUSDT(spot),ETHUSDT(swap)` 这类字符串中的币种数量。"""

    normalized = _normalize_optional_text(text)
    if not normalized:
        return 0
    return len([item for item in normalized.split(",") if item.strip()])


def _parse_symbol_items(text: object) -> list[tuple[str, int]]:
    """把差异字符串解析回 `(symbol, is_spot)` 列表。"""

    normalized = _normalize_optional_text(text)
    if not normalized:
        return []

    items: list[tuple[str, int]] = []
    for raw_item in normalized.split(","):
        item = raw_item.strip()
        if not item or "(" not in item or not item.endswith(")"):
            continue
        symbol, spot_tag = item[:-1].rsplit("(", 1)
        items.append((_normalize_symbol(symbol), 1 if spot_tag == "spot" else 0))
    return items


def _format_hour_symbol_diff_detail(backtest_only: object, live_only: object) -> str:
    """把同一小时的回测/实盘独有币种格式化成明细文本。"""

    left = _normalize_optional_text(backtest_only) or "无"
    right = _normalize_optional_text(live_only) or "无"
    return f"回测仅有: {left}; 实盘仅有: {right}"


def _build_hour_symbol_pool_diff_detail(
    backtest_prepared: pd.DataFrame,
    live_prepared: pd.DataFrame,
) -> pd.Series:
    """基于当小时币种池构造双侧差异明细。"""

    time_points = sorted(set(backtest_prepared["时间"].dropna()) | set(live_prepared["时间"].dropna()))
    rows: list[dict[str, object]] = []
    for time_point in time_points:
        back_pairs = {
            (symbol, int(is_spot))
            for symbol, is_spot in zip(
                backtest_prepared.loc[backtest_prepared["时间"] == time_point, "币种"],
                backtest_prepared.loc[backtest_prepared["时间"] == time_point, "is_spot"],
            )
            if symbol
        }
        live_pairs = {
            (symbol, int(is_spot))
            for symbol, is_spot in zip(
                live_prepared.loc[live_prepared["时间"] == time_point, "币种"],
                live_prepared.loc[live_prepared["时间"] == time_point, "is_spot"],
            )
            if symbol
        }
        rows.append(
            {
                "时间": time_point,
                "当小时币种池差异明细": _format_hour_symbol_diff_detail(
                    _format_symbol_pairs(back_pairs - live_pairs),
                    _format_symbol_pairs(live_pairs - back_pairs),
                ),
            }
        )

    if not rows:
        return pd.Series(dtype="object")
    return pd.DataFrame(rows).set_index("时间")["当小时币种池差异明细"]


def _expand_selection_diff_pairs(selection_diff_df: pd.DataFrame) -> pd.DataFrame:
    """把子策略选币差异表展开成逐币种差异行。

    Args:
        selection_diff_df: `compare_substrategy_selection` 的汇总结果。

    Returns:
        包含 `时间`、`币种`、`is_spot`、`来源`、`子策略` 的差异明细表。
    """

    rows: list[dict[str, object]] = []
    for _, row in selection_diff_df.iterrows():
        for source_column, source_name in (("回测仅有", "回测仅有"), ("实盘仅有", "实盘仅有")):
            for symbol, is_spot in _parse_symbol_items(row[source_column]):
                rows.append(
                    {
                        "时间": row["时间"],
                        "币种": symbol,
                        "is_spot": is_spot,
                        "来源": source_name,
                        "子策略": row["子策略"],
                    }
                )
    return pd.DataFrame(rows, columns=["时间", "币种", "is_spot", "来源", "子策略"])


def _list_factor_names(cache_dir: Path) -> list[str]:
    """列出 cache 目录中的因子文件名，兼容 parquet / pkl 两种格式。"""

    names: set[str] = set()
    for suffix in CACHE_TABLE_SUFFIXES:
        for path in cache_dir.glob(f"factor_*{suffix}"):
            names.add(path.stem.replace("factor_", "", 1))
    return sorted(names)


def _load_factor_cache_frame(
    cache_dir: Path,
    factor_names: list[str],
    common_times: pd.DatetimeIndex | None = None,
    diff_pairs_df: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """加载基础 K 线并拼接共同因子列。

    Args:
        cache_dir: cache 目录。
        factor_names: 需要读取的因子名列表。
        common_times: 可选的共同时间窗口；传入时先按时间裁切基础 K 线。
        diff_pairs_df: 可选的差异币种集合；传入时进一步按 `时间+币种+is_spot` 裁切。

    Returns:
        拼好因子列后的 DataFrame。
    """

    if common_times is not None and len(common_times) == 0:
        # 共同时间显式为空时早退，避免全量 kline 去和每个因子合并。
        return pd.DataFrame()

    base_path = _resolve_cache_file(cache_dir, "all_factors_kline")
    if base_path is None:
        return pd.DataFrame()

    base_df = _read_cache_table(base_path).copy()
    if "是否交易" in base_df.columns:
        base_df = base_df[base_df["是否交易"] == 1].copy()
    if base_df.empty:
        return base_df.reset_index(drop=True)

    time_col = _resolve_time_column(base_df)
    symbol_col = _resolve_symbol_column(base_df)
    base_df[time_col] = _to_naive_time(base_df[time_col])
    base_df["_normalized_symbol"] = base_df[symbol_col].map(_normalize_symbol)
    if common_times is not None and len(common_times) > 0:
        allowed_times = set(pd.to_datetime(common_times))
        base_df = base_df[base_df[time_col].isin(allowed_times)].copy()
    if diff_pairs_df is not None and not diff_pairs_df.empty:
        required_keys = {
            (pd.Timestamp(row["时间"]), _normalize_symbol(row["币种"]), int(row["is_spot"]))
            for _, row in diff_pairs_df.iterrows()
        }
        base_df = base_df[
            [
                (time_value, symbol_value, int(is_spot_value)) in required_keys
                for time_value, symbol_value, is_spot_value in zip(
                    base_df[time_col],
                    base_df["_normalized_symbol"],
                    base_df["is_spot"],
                )
            ]
        ].copy()
    if base_df.empty:
        return base_df.drop(columns=["_normalized_symbol"], errors="ignore").reset_index(drop=True)

    filtered_index = base_df.index.to_list()

    def _load_single_factor(factor_name: str) -> tuple[str, pd.Series | None]:
        factor_path = _resolve_cache_file(cache_dir, f"factor_{factor_name}")
        if factor_path is None:
            return factor_name, None
        factor_series = _read_cache_factor_series(factor_path, factor_name)
        try:
            filtered_series = factor_series.loc[filtered_index].reset_index(drop=True)
        finally:
            del factor_series
            gc.collect()
        return factor_name, filtered_series

    max_workers = min(max(os.cpu_count() or 1, 1), max(len(factor_names), 1), 4)
    if len(factor_names) <= 1:
        factor_items = [_load_single_factor(factor_name) for factor_name in factor_names]
    else:
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            factor_items = list(executor.map(_load_single_factor, factor_names))

    base_df = base_df.reset_index(drop=True)
    for factor_name in factor_names:
        base_df[factor_name] = pd.NA
    for factor_name, factor_series in factor_items:
        if factor_series is not None:
            base_df[factor_name] = factor_series

    base_df = base_df.drop(columns=["_normalized_symbol"], errors="ignore")
    gc.collect()
    return base_df.reset_index(drop=True)


def _load_hour_pool_cache_frame(
    cache_dir: Path,
    common_times: pd.DatetimeIndex | None = None,
) -> pd.DataFrame:
    """仅读取全量公共时间币池所需的最小字段。"""

    if common_times is not None and len(common_times) == 0:
        # 共同时间显式为空（例如所有子策略窗口错开）时早退，避免后续对全量 kline
        # 做 map+drop_duplicates。BT cache 可达数千万行，曾导致脚本卡 10+ 分钟。
        return pd.DataFrame(columns=["时间", "币种", "is_spot"])

    base_path = _resolve_cache_file(cache_dir, "all_factors_kline")
    if base_path is None:
        return pd.DataFrame(columns=["时间", "币种", "is_spot"])

    base_df = _read_cache_table(base_path)
    if "是否交易" in base_df.columns:
        base_df = base_df[base_df["是否交易"] == 1].copy()
    if base_df.empty:
        return pd.DataFrame(columns=["时间", "币种", "is_spot"])

    time_col = _resolve_time_column(base_df)
    symbol_col = _resolve_symbol_column(base_df)
    base_df["时间"] = _to_naive_time(base_df[time_col])
    if common_times is not None and len(common_times) > 0:
        base_df = base_df[base_df["时间"].isin(set(pd.to_datetime(common_times)))].copy()
    if base_df.empty:
        return pd.DataFrame(columns=["时间", "币种", "is_spot"])

    base_df["币种"] = base_df[symbol_col].map(_normalize_symbol)
    result = base_df[["时间", "币种", "is_spot"]].drop_duplicates().reset_index(drop=True)
    del base_df
    gc.collect()
    return result


def _load_selection_compare(
    context: CompareContext,
    selection_inputs: list[tuple[str, str, pd.DataFrame, pd.DataFrame]],
    global_common_times: pd.DatetimeIndex,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, int, list[str]]:
    """构造所有子策略的选币差异表与因子差异表。

    Args:
        context: 已解析的目录上下文。

    Returns:
        五元组：
        - 子策略选币差异汇总表。
        - 因子差异明细表。
        - 展开后的差异币种明细表（diff_pairs_df）。
        - 选币共同小时数（selection_time_count）。
        - 本模块产生的告警列表。
    """

    alerts: list[str] = []
    diff_frames: list[pd.DataFrame] = []
    diff_pair_frames: list[pd.DataFrame] = []
    selection_time_count = len(global_common_times)

    for strategy_name, strategy_filter_value, backtest_df, live_df in selection_inputs:
        selection_diff = compare_substrategy_selection(
            backtest_df,
            live_df,
            strategy_filter_value,
            display_name=strategy_name,
            all_times=list(global_common_times),
        )
        if not selection_diff.empty:
            diff_frames.append(selection_diff)
            diff_pair_frames.append(_expand_selection_diff_pairs(selection_diff))

    selection_diff_df = (
        pd.concat(diff_frames, ignore_index=True)
        if diff_frames
        else pd.DataFrame(columns=["时间", "子策略", "回测仅有", "实盘仅有", "一致度"])
    )
    if not selection_diff_df.empty:
        selection_diff_df = selection_diff_df.sort_values(["时间", "子策略"], ascending=[False, True], kind="stable").reset_index(drop=True)
    diff_pairs_df = (
        pd.concat(diff_pair_frames, ignore_index=True)
        if diff_pair_frames
        else pd.DataFrame(columns=["时间", "币种", "is_spot", "来源", "子策略", "当小时币种差异明细"])
    )
    if not diff_pairs_df.empty:
        diff_pairs_df = diff_pairs_df.sort_values(["时间", "子策略", "币种"], ascending=[False, True, True], kind="stable").reset_index(drop=True)

    if selection_diff_df.empty and diff_pairs_df.empty:
        return selection_diff_df, pd.DataFrame(), diff_pairs_df, selection_time_count, alerts

    backtest_cache_dir = context.project_root / "data" / "cache"
    live_cache_dir = context.cache_dir
    missing_cache_alerts: list[str] = []
    if not backtest_cache_dir.exists():
        missing_cache_alerts.append(
            f"回测侧因子 cache 缺失: {_project_relative_path(backtest_cache_dir, context.project_root)}。"
        )
    if not live_cache_dir.exists():
        missing_cache_alerts.append(
            f"实盘侧因子 cache 缺失: {_project_relative_path(live_cache_dir, context.project_root)}。"
        )
    if missing_cache_alerts:
        alerts.extend(missing_cache_alerts)
        alerts.append("因子值差异表已降级为空。")
        return selection_diff_df, pd.DataFrame(), diff_pairs_df, selection_time_count, alerts

    common_factors = sorted(set(_list_factor_names(backtest_cache_dir)) & set(_list_factor_names(live_cache_dir)))
    if not common_factors:
        alerts.append(
            "找不到共同因子文件，因子值差异表已降级为空。"
            f"回测 cache: {_project_relative_path(backtest_cache_dir, context.project_root)}；"
            f"实盘 cache: {_project_relative_path(live_cache_dir, context.project_root)}。"
            f"可能缺少策略 {context.strategy_pool_dir.name} 的回测 cache。"
        )
        return selection_diff_df, pd.DataFrame(), diff_pairs_df, selection_time_count, alerts

    backtest_factor_df = _load_factor_cache_frame(
        backtest_cache_dir,
        common_factors,
        common_times=global_common_times,
        diff_pairs_df=diff_pairs_df,
    )
    live_factor_df = _load_factor_cache_frame(
        live_cache_dir,
        common_factors,
        common_times=global_common_times,
        diff_pairs_df=diff_pairs_df,
    )
    factor_diff_df = enrich_factor_diff_rows(diff_pairs_df, backtest_factor_df, live_factor_df, common_factors)
    del backtest_factor_df
    del live_factor_df
    gc.collect()
    if not factor_diff_df.empty:
        factor_diff_df = factor_diff_df.sort_values(["时间", "子策略", "币种"], ascending=[False, True, True], kind="stable").reset_index(drop=True)
    return selection_diff_df, factor_diff_df, diff_pairs_df, selection_time_count, alerts


def _max_drawdown(net_value: pd.Series) -> float:
    """计算净值序列的最大回撤绝对值。"""

    cleaned = net_value.astype(float)
    return float((cleaned / cleaned.cummax() - 1).min() * -1)


def _bounded_score(value: float) -> float:
    """把任意分值约束到 0-100。"""

    return round(max(0.0, min(100.0, value)), 2)


def _score_curve_frame(df: pd.DataFrame, left_col: str, right_col: str) -> float:
    """给两条净值曲线做一个轻量相似度评分。"""

    if df.empty:
        return 0.0

    correlation = df[[left_col, right_col]].corr().iloc[0, 1] if len(df) > 1 else 1.0
    correlation = 0.0 if pd.isna(correlation) else max(float(correlation), 0.0)
    end_gap = min(abs(float(df[right_col].iloc[-1]) - float(df[left_col].iloc[-1])), 1.0)
    drawdown_gap = min(abs(_max_drawdown(df[left_col]) - _max_drawdown(df[right_col])), 1.0)
    raw_excess_std = float((df["超额曲线"] - 1).std(ddof=0))
    excess_std = min(raw_excess_std if pd.notna(raw_excess_std) else 0.0, 1.0)
    return _bounded_score(correlation * 35 + (1 - end_gap) * 25 + (1 - drawdown_gap) * 20 + (1 - excess_std) * 20)


def _score_ratio_frame(df: pd.DataFrame) -> float:
    """给仓位比例对比表打一个轻量分数。"""

    if df.empty:
        return 0.0

    abs_diff = (df["实盘仓位比例"] - df["回测仓位比例"]).abs()
    mean_gap = min(float(abs_diff.mean()), 1.0)
    max_gap = min(float(abs_diff.max()), 1.0)
    streak_flag = abs_diff > 0.05
    longest_streak = 0
    current = 0
    for flagged in streak_flag.tolist():
        current = current + 1 if flagged else 0
        longest_streak = max(longest_streak, current)
    streak_ratio = min(longest_streak / max(len(df), 1), 1.0)
    return _bounded_score((1 - mean_gap) * 50 + (1 - max_gap) * 30 + (1 - streak_ratio) * 20)


def _score_selection_frame(selection_diff_df: pd.DataFrame, total_hours: int, compare_group_count: int = 1) -> float:
    """给选币一致度做轻量评分。"""

    if total_hours <= 0 or compare_group_count <= 0:
        return 0.0

    total_compare_units = total_hours * compare_group_count
    diff_compare_units = len(selection_diff_df)
    avg_jaccard = ((total_compare_units - diff_compare_units) + selection_diff_df["一致度"].sum()) / total_compare_units
    diff_hour_ratio = diff_compare_units / total_compare_units
    diff_symbol_ratio = min(
        float(
            selection_diff_df["回测仅有"].map(_count_diff_symbols).add(
                selection_diff_df["实盘仅有"].map(_count_diff_symbols)
            ).sum()
        )
        / max(total_compare_units * 2, 1),
        1.0,
    )
    return _bounded_score(avg_jaccard * 60 + (1 - diff_hour_ratio) * 25 + (1 - diff_symbol_ratio) * 15)


def _format_time_text(value: object) -> str:
    """把时间值格式化成适合报告展示的整洁文本。"""

    if value is None or pd.isna(value):
        return "—"
    return pd.Timestamp(value).strftime("%Y-%m-%d %H:%M")


def _safe_relative_gap(left_value: object, right_value: object) -> float:
    """计算两个数值之间的相对偏离，分母使用左值的绝对值。"""

    left_num = pd.to_numeric(pd.Series([left_value]), errors="coerce").iloc[0]
    right_num = pd.to_numeric(pd.Series([right_value]), errors="coerce").iloc[0]
    if pd.isna(left_num) or pd.isna(right_num):
        return 0.0
    left = float(left_num)
    right = float(right_num)
    denominator = abs(left) if abs(left) > 1e-12 else 1.0
    return abs(right - left) / denominator


def _build_total_curve_summary(total_curve_df: pd.DataFrame, score: float) -> str:
    """生成总策略曲线模块的一句话摘要。"""

    if total_curve_df.empty:
        return "总策略曲线缺少共同小时，当前无法判断。"

    compare_col = "基金净值法实盘净值" if "基金净值法实盘净值" in total_curve_df.columns else "原始实盘净值"
    end_gap = _safe_relative_gap(total_curve_df["回测净值"].iloc[-1], total_curve_df[compare_col].iloc[-1])
    reference_hint = ""
    if "基金净值法实盘净值" in total_curve_df.columns and "原始实盘净值" in total_curve_df.columns:
        reference_gap = _safe_relative_gap(
            total_curve_df["基金净值法实盘净值"].iloc[-1],
            total_curve_df["原始实盘净值"].iloc[-1],
        )
        if reference_gap >= 0.15:
            reference_hint = " 原始实盘净值受资金划转影响较明显。"

    if score >= 90:
        return f"共同 {len(total_curve_df)} 小时，总曲线整体贴近，终点偏离 {end_gap * 100:.1f}%。"
    if score >= 75:
        return f"共同 {len(total_curve_df)} 小时，总曲线整体接近，但局部有漂移，终点偏离 {end_gap * 100:.1f}%。"
    if score >= 55:
        return f"共同 {len(total_curve_df)} 小时，总曲线存在一定偏差，终点偏离 {end_gap * 100:.1f}%。{reference_hint}".strip()
    return f"共同 {len(total_curve_df)} 小时，总曲线差异较大，终点偏离 {end_gap * 100:.1f}%。{reference_hint}".strip()


def _build_substrategy_score_frame(substrategy_curve_df: pd.DataFrame) -> pd.DataFrame:
    """把子策略逐条曲线明细汇总成可展示的评分明细表。"""

    if substrategy_curve_df.empty:
        return pd.DataFrame(
            columns=["子策略", "共同时间点数", "共同开始", "共同结束", "终点偏离", "分数", "等级", "摘要"]
        )

    rows: list[dict[str, object]] = []
    for substrategy_name, group in substrategy_curve_df.groupby("子策略", sort=True):
        score = _score_curve_frame(group, "回测净值", "实盘净值")
        end_gap = _safe_relative_gap(group["回测净值"].iloc[-1], group["实盘净值"].iloc[-1])
        grade = grade_score(score)
        if score >= 90:
            summary = "共同区间内曲线高度一致。"
        elif score >= 75:
            summary = "整体一致，少量时段出现轻微漂移。"
        elif score >= 55:
            summary = "存在一定漂移，建议核对子策略执行细节。"
        else:
            summary = "差异较大，需优先排查子策略链路。"

        rows.append(
            {
                "子策略": substrategy_name,
                "共同时间点数": len(group),
                "共同开始": _format_time_text(group["candle_begin_time"].iloc[0]),
                "共同结束": _format_time_text(group["candle_begin_time"].iloc[-1]),
                "终点偏离": end_gap,
                "分数": score,
                "等级": grade,
                "摘要": summary,
            }
        )

    return pd.DataFrame(rows).sort_values(["分数", "子策略"], ascending=[True, True]).reset_index(drop=True)


def _build_substrategy_curve_summary(substrategy_score_df: pd.DataFrame) -> str:
    """生成子策略曲线模块的一句话摘要。"""

    if substrategy_score_df.empty:
        return "暂无可比较的子策略曲线。"

    drift_count = int((substrategy_score_df["分数"] < 75).sum())
    if drift_count == 0:
        return f"{len(substrategy_score_df)} 个子策略在共同区间内全部保持一致。"
    return f"{len(substrategy_score_df)} 个子策略中有 {drift_count} 个出现明显漂移。"


def _build_ratio_summary(ratio_compare_df: pd.DataFrame, score: float) -> str:
    """生成仓位比例模块的一句话摘要。"""

    if ratio_compare_df.empty:
        return "仓位比例缺少共同小时，当前无法判断。"

    abs_diff = (ratio_compare_df["实盘仓位比例"] - ratio_compare_df["回测仓位比例"]).abs()
    mean_gap = float(abs_diff.mean())
    max_gap = float(abs_diff.max())
    if score >= 90:
        return f"仓位比例大多数时段一致，平均偏差 {mean_gap:.3f}，最大偏差 {max_gap:.3f}。"
    if score >= 75:
        return f"仓位比例整体接近，平均偏差 {mean_gap:.3f}，局部有短时漂移。"
    if score >= 55:
        return f"仓位比例存在一定偏差，平均偏差 {mean_gap:.3f}，最大偏差 {max_gap:.3f}。"
    return f"仓位比例差异较大，平均偏差 {mean_gap:.3f}，最大偏差 {max_gap:.3f}。"


def _build_selection_summary(selection_diff_df: pd.DataFrame, total_hours: int, score: float) -> str:
    """生成选币一致度模块的一句话摘要。"""

    if total_hours <= 0:
        return "缺少可比较的选币小时。"
    if selection_diff_df.empty:
        return f"共同区间 {total_hours} 个小时内选币完全一致。"

    diff_hour_count = _count_unique_time_points(selection_diff_df, "时间")
    diff_hour_ratio = diff_hour_count / total_hours
    diff_symbol_count = int(
        selection_diff_df["回测仅有"].map(_count_diff_symbols).add(selection_diff_df["实盘仅有"].map(_count_diff_symbols)).sum()
    )
    if score >= 75:
        return f"仅 {diff_hour_count} 个小时出现选币差异，占比 {diff_hour_ratio * 100:.1f}%。"
    if score >= 55:
        return f"共有 {diff_hour_count} 个小时出现选币差异，累计 {diff_symbol_count} 条差异币种。"
    return f"选币差异较多，共 {diff_hour_count} 个小时、{diff_symbol_count} 条差异币种。"


def _score_factor_frame(factor_diff_df: pd.DataFrame) -> float | None:
    """计算因子一致度分数。

    Returns:
        0-100 分；如果没有可评估的因子列则返回 None。
    """

    if factor_diff_df.empty:
        return 100.0

    factor_names = [
        column.replace("回测_", "", 1)
        for column in factor_diff_df.columns
        if str(column).startswith("回测_") and f"实盘_{str(column).replace('回测_', '', 1)}" in factor_diff_df.columns
    ]
    if not factor_names:
        return None

    scores: list[float] = []
    for factor_name in factor_names:
        left = factor_diff_df[f"回测_{factor_name}"]
        right = factor_diff_df[f"实盘_{factor_name}"]
        left_num = pd.to_numeric(left, errors="coerce")
        right_num = pd.to_numeric(right, errors="coerce")
        numeric_mask = left_num.notna() & right_num.notna()
        if numeric_mask.any():
            denominator = pd.concat([left_num[numeric_mask].abs(), right_num[numeric_mask].abs()], axis=1).max(axis=1).clip(lower=1e-9)
            similarity = 1 - ((left_num[numeric_mask] - right_num[numeric_mask]).abs() / denominator).clip(upper=1.0)
            scores.extend(similarity.tolist())
        else:
            comparable_mask = left.notna() & right.notna()
            if comparable_mask.any():
                left_values = left[comparable_mask].astype(str)
                right_values = right[comparable_mask].astype(str)
                equality_scores = [1.0 if left_item == right_item else 0.0 for left_item, right_item in zip(left_values, right_values)]
                scores.extend(equality_scores)

    if not scores:
        return None
    return _bounded_score(float(pd.Series(scores, dtype=float).mean() * 100))


def _build_factor_summary(
    factor_diff_df: pd.DataFrame,
    factor_score: float | None,
    alerts: list[str],
) -> tuple[object, str, str]:
    """构造总览中的因子一致度展示字段。"""

    if any("cache" in alert or "共同因子" in alert for alert in alerts):
        return pd.NA, "输入不足", "因子输入不足，当前无法评估一致度。"
    if factor_diff_df.empty:
        return 100.0, grade_score(100.0), "共同区间内因子完全一致。"
    if factor_score is None:
        return pd.NA, "输入不足", "缺少可比较的因子列。"
    grade = grade_score(factor_score)
    if factor_score >= 90:
        summary = "因子值整体一致，仅有轻微差异。"
    elif factor_score >= 75:
        summary = "因子值整体较接近，局部存在偏差。"
    elif factor_score >= 55:
        summary = "因子值存在一定差异，建议结合选币差异排查。"
    else:
        summary = "因子值差异较大，需要重点排查因子链路。"
    return factor_score, grade, summary


def _build_hour_pool_compare_df(factor_diff_df: pd.DataFrame, selection_diff_df: pd.DataFrame) -> pd.DataFrame:
    """优先按选币差异汇总构造小时币池对比表。"""

    required_columns = [
        "时间",
        "回测_spot_当小时币种数量",
        "实盘_spot_当小时币种数量",
        "回测_swap_当小时币种数量",
        "实盘_swap_当小时币种数量",
        "当小时币种池差异明细",
    ]
    if selection_diff_df.empty:
        if not factor_diff_df.empty and all(column in factor_diff_df.columns for column in required_columns):
            return (
                factor_diff_df[required_columns]
                .drop_duplicates()
                .sort_values("时间", ascending=False, kind="stable")
                .reset_index(drop=True)
            )
        return pd.DataFrame(columns=required_columns)

    rows: list[dict[str, object]] = []
    for time_point, group in selection_diff_df.groupby("时间", sort=False):
        backtest_items: list[tuple[str, int]] = []
        live_items: list[tuple[str, int]] = []
        for _, row in group.iterrows():
            backtest_items.extend(_parse_symbol_items(row.get("回测仅有")))
            live_items.extend(_parse_symbol_items(row.get("实盘仅有")))
        backtest_set = set(backtest_items)
        live_set = set(live_items)
        backtest_spot_count = sum(1 for _, is_spot in backtest_set if int(is_spot) == 1)
        backtest_swap_count = sum(1 for _, is_spot in backtest_set if int(is_spot) == 0)
        live_spot_count = sum(1 for _, is_spot in live_set if int(is_spot) == 1)
        live_swap_count = sum(1 for _, is_spot in live_set if int(is_spot) == 0)
        rows.append(
            {
                "时间": time_point,
                "回测_spot_当小时币种数量": backtest_spot_count,
                "实盘_spot_当小时币种数量": live_spot_count,
                "回测_swap_当小时币种数量": backtest_swap_count,
                "实盘_swap_当小时币种数量": live_swap_count,
                "当小时币种池差异明细": _format_hour_symbol_diff_detail(
                    _format_symbol_pairs(backtest_set),
                    _format_symbol_pairs(live_set),
                ),
            }
        )

    return pd.DataFrame(rows, columns=required_columns).sort_values("时间", ascending=False, kind="stable").reset_index(drop=True)


def _build_hour_pool_compare_from_pool_frames(
    backtest_pool_df: pd.DataFrame,
    live_pool_df: pd.DataFrame,
) -> pd.DataFrame:
    """基于全量公共时间币池构造小时币池对比表。"""

    required_columns = [
        "时间",
        "回测_spot_当小时币种数量",
        "实盘_spot_当小时币种数量",
        "回测_swap_当小时币种数量",
        "实盘_swap_当小时币种数量",
        "当小时币种池差异明细",
    ]
    if backtest_pool_df.empty and live_pool_df.empty:
        return pd.DataFrame(columns=required_columns)

    time_points = sorted(set(backtest_pool_df.get("时间", pd.Series(dtype="datetime64[ns]")).dropna()) | set(live_pool_df.get("时间", pd.Series(dtype="datetime64[ns]")).dropna()))
    rows: list[dict[str, object]] = []
    for time_point in time_points:
        back_pairs = {
            (symbol, int(is_spot))
            for symbol, is_spot in zip(
                backtest_pool_df.loc[backtest_pool_df["时间"] == time_point, "币种"],
                backtest_pool_df.loc[backtest_pool_df["时间"] == time_point, "is_spot"],
            )
            if symbol
        }
        live_pairs = {
            (symbol, int(is_spot))
            for symbol, is_spot in zip(
                live_pool_df.loc[live_pool_df["时间"] == time_point, "币种"],
                live_pool_df.loc[live_pool_df["时间"] == time_point, "is_spot"],
            )
            if symbol
        }
        back_spot = {symbol for symbol, is_spot in back_pairs if int(is_spot) == 1}
        live_spot = {symbol for symbol, is_spot in live_pairs if int(is_spot) == 1}
        back_swap = {symbol for symbol, is_spot in back_pairs if int(is_spot) == 0}
        live_swap = {symbol for symbol, is_spot in live_pairs if int(is_spot) == 0}
        rows.append(
            {
                "时间": time_point,
                "回测_spot_当小时币种数量": len(back_spot),
                "实盘_spot_当小时币种数量": len(live_spot),
                "回测_swap_当小时币种数量": len(back_swap),
                "实盘_swap_当小时币种数量": len(live_swap),
                "当小时币种池差异明细": _format_hour_symbol_diff_detail(
                    _format_symbol_pairs(back_pairs - live_pairs),
                    _format_symbol_pairs(live_pairs - back_pairs),
                ),
            }
        )

    return pd.DataFrame(rows, columns=required_columns).sort_values("时间", ascending=False, kind="stable").reset_index(drop=True)


def _weighted_group_score(score_series: pd.Series, weights: dict[str, float]) -> float | None:
    """按给定权重计算一组模块分数，自动忽略缺失项并重归一权重。"""

    available_items = [
        (module_name, weight)
        for module_name, weight in weights.items()
        if module_name in score_series.index and pd.notna(score_series[module_name])
    ]
    if not available_items:
        return None

    total_weight = sum(weight for _, weight in available_items)
    return sum(float(score_series[module_name]) * weight for module_name, weight in available_items) / total_weight


def _compute_overall_score(score_summary_df: pd.DataFrame) -> float:
    """按分层评分方案计算总分。"""

    if score_summary_df.empty:
        return 0.0

    score_series = pd.to_numeric(score_summary_df.set_index("模块")["分数"], errors="coerce")
    execution_score = _weighted_group_score(
        score_series,
        {"总策略曲线": 0.4, "子策略曲线": 0.35, "仓位比例": 0.25},
    )
    structure_score = _weighted_group_score(
        score_series,
        {"选币一致度": 0.7, "因子一致度": 0.3},
    )

    layer_items: list[tuple[float, float]] = []
    if execution_score is not None:
        layer_items.append((execution_score, 0.3))
    if structure_score is not None:
        layer_items.append((structure_score, 0.7))
    if not layer_items:
        return 0.0

    total_layer_weight = sum(weight for _, weight in layer_items)
    overall_raw = sum(score * weight for score, weight in layer_items) / total_layer_weight
    return _bounded_score(overall_raw)


def build_report_payload(
    context: CompareContext,
    config: CompareConfig,
    progress: Callable[[str], None] | None = None,
) -> dict:
    """基于真实输入数据构造报告载荷。

    Args:
        context: 已解析的目录上下文。
        config: 运行配置。

    Returns:
        供 HTML 报告消费的统一 payload，包含 summary/sections/tables/alerts。
    """

    alerts: list[str] = []
    _emit_progress(progress, "检查分钟偏移")
    backtest_minute_offset, live_minute_offset = _resolve_compare_minute_offsets(context)
    _emit_progress(progress, "读取选币输入")
    selection_inputs, selection_input_alerts = _load_selection_inputs(context)
    alerts.extend(selection_input_alerts)
    global_common_times, selection_inputs, common_time_alerts = _resolve_global_common_selection_times(selection_inputs)
    alerts.extend(common_time_alerts)
    if len(global_common_times) == 0:
        alerts.append("所有子策略选币结果缺少统一共同时间窗口，曲线与差异模块已降级为空。")

    _emit_progress(progress, "读取总策略资金曲线")
    total_curve_df, total_curve_alerts = _load_total_curve_compare(
        context,
        global_common_times,
        config.utc_offset,
        live_minute_offset=live_minute_offset,
    )
    alerts.extend(total_curve_alerts)

    _emit_progress(progress, "读取子策略资金曲线")
    substrategy_curve_df, substrategy_curve_alerts = _load_substrategy_curve_compare(context, global_common_times)
    alerts.extend(substrategy_curve_alerts)

    _emit_progress(progress, "读取仓位比例")
    ratio_compare_df, ratio_alerts = _load_ratio_compare(context, global_common_times)
    alerts.extend(ratio_alerts)

    effective_common_times = _resolve_effective_common_times(
        global_common_times,
        [
            (total_curve_df, "candle_begin_time"),
            (substrategy_curve_df, "candle_begin_time"),
            (ratio_compare_df, "candle_begin_time"),
        ],
    )
    if len(effective_common_times) > 0:
        total_curve_df = _filter_frame_to_common_times(total_curve_df, "candle_begin_time", effective_common_times)
        total_curve_df = _renormalize_curve_columns(total_curve_df, ["回测净值", "基金净值法实盘净值", "原始实盘净值", "超额曲线"])
        substrategy_curve_df = _filter_frame_to_common_times(
            substrategy_curve_df,
            "candle_begin_time",
            effective_common_times,
        )
        substrategy_curve_df = _renormalize_curve_columns(substrategy_curve_df, ["回测净值", "实盘净值", "超额曲线"])
        ratio_compare_df = _filter_frame_to_common_times(ratio_compare_df, "candle_begin_time", effective_common_times)
        ratio_compare_df = _renormalize_curve_columns(ratio_compare_df, ["超额曲线"])
    else:
        effective_common_times = global_common_times

    _emit_progress(progress, "读取选币差异")
    selection_diff_df, factor_diff_df, diff_pairs_df, selection_time_count, selection_alerts = _load_selection_compare(
        context,
        selection_inputs,
        effective_common_times,
    )
    alerts.extend(selection_alerts)
    _emit_progress(progress, "读取因子差异")

    total_compare_col = (
        "基金净值法实盘净值" if "基金净值法实盘净值" in total_curve_df.columns else "原始实盘净值"
    )
    total_score = _score_curve_frame(total_curve_df, "回测净值", total_compare_col)
    substrategy_score_df = _build_substrategy_score_frame(substrategy_curve_df)
    substrategy_score = (
        _bounded_score(float(substrategy_score_df["分数"].mean())) if not substrategy_score_df.empty else 0.0
    )
    ratio_score = _score_ratio_frame(ratio_compare_df)
    selection_score = _score_selection_frame(selection_diff_df, selection_time_count, compare_group_count=len(selection_inputs))
    factor_score = _score_factor_frame(factor_diff_df)
    backtest_pool_df = _load_hour_pool_cache_frame(context.project_root / "data" / "cache", effective_common_times)
    live_pool_df = _load_hour_pool_cache_frame(context.cache_dir, effective_common_times)
    hour_pool_compare_df = _build_hour_pool_compare_from_pool_frames(backtest_pool_df, live_pool_df)
    if hour_pool_compare_df.empty:
        hour_pool_compare_df = _build_hour_pool_compare_df(factor_diff_df, selection_diff_df)
    del backtest_pool_df
    del live_pool_df
    gc.collect()
    factor_display_df = factor_diff_df.drop(
        columns=[
            "回测_spot_当小时币种数量",
            "实盘_spot_当小时币种数量",
            "回测_swap_当小时币种数量",
            "实盘_swap_当小时币种数量",
            "当小时币种池差异明细",
        ],
        errors="ignore",
    )

    total_summary = _build_total_curve_summary(total_curve_df, total_score)
    substrategy_summary = _build_substrategy_curve_summary(substrategy_score_df)
    ratio_summary = _build_ratio_summary(ratio_compare_df, ratio_score)
    selection_summary = _build_selection_summary(selection_diff_df, selection_time_count, selection_score)
    factor_consistency, factor_consistency_grade, factor_consistency_summary = _build_factor_summary(
        factor_diff_df,
        factor_score,
        alerts,
    )
    factor_summary = "已输出因子差异明细。" if not factor_display_df.empty else "无差异"
    hour_pool_summary = "已输出当小时币种池差异明细。" if not hour_pool_compare_df.empty else "无差异"
    if pd.isna(factor_consistency):
        alerts.append("因子数据缺失，结构层权重已全部归入选币一致度，总分仅供参考。")

    score_summary_df = pd.DataFrame(
        [
            {"模块": "总策略曲线", "分数": total_score, "等级": grade_score(total_score), "摘要": total_summary},
            {"模块": "子策略曲线", "分数": substrategy_score, "等级": grade_score(substrategy_score), "摘要": substrategy_summary},
            {"模块": "仓位比例", "分数": ratio_score, "等级": grade_score(ratio_score), "摘要": ratio_summary},
            {"模块": "选币一致度", "分数": selection_score, "等级": grade_score(selection_score), "摘要": selection_summary},
            {
                "模块": "因子一致度",
                "分数": factor_consistency,
                "等级": factor_consistency_grade,
                "摘要": factor_consistency_summary,
            },
        ]
    )
    overall_score = _compute_overall_score(score_summary_df)
    overall_grade = grade_score(overall_score)

    sections = {
        "总策略资金曲线对比": pd.DataFrame(
            [
                {
                    "共同时间点数": len(total_curve_df),
                    "共同开始": _format_time_text(total_curve_df["candle_begin_time"].iloc[0]) if not total_curve_df.empty else pd.NA,
                    "共同结束": _format_time_text(total_curve_df["candle_begin_time"].iloc[-1]) if not total_curve_df.empty else pd.NA,
                    "本地回测终点净值": total_curve_df["回测净值"].iloc[-1] if not total_curve_df.empty else pd.NA,
                    "基金净值法实盘终点净值": (
                        total_curve_df["基金净值法实盘净值"].iloc[-1]
                        if "基金净值法实盘净值" in total_curve_df.columns and not total_curve_df.empty
                        else pd.NA
                    ),
                    "图表说明": "基金净值法：已经去除了加减仓的影响。",
                    "模块分数": total_score,
                    "模块等级": grade_score(total_score),
                    "摘要": total_summary,
                }
            ]
        ),
        "子策略资金曲线对比": substrategy_score_df,
        "仓位比例对比": pd.DataFrame(
            [
                {
                    "共同时间点数": _count_unique_time_points(ratio_compare_df, "candle_begin_time"),
                    "共同开始": _format_time_text(ratio_compare_df["candle_begin_time"].iloc[0]) if not ratio_compare_df.empty else pd.NA,
                    "共同结束": _format_time_text(ratio_compare_df["candle_begin_time"].iloc[-1]) if not ratio_compare_df.empty else pd.NA,
                    "平均绝对偏差": (
                        (ratio_compare_df["实盘仓位比例"] - ratio_compare_df["回测仓位比例"]).abs().mean()
                        if not ratio_compare_df.empty
                        else pd.NA
                    ),
                    "模块分数": ratio_score,
                    "模块等级": grade_score(ratio_score),
                    "摘要": ratio_summary,
                }
            ]
        ),
        "子策略选币对比": pd.DataFrame(
            [
                {
                    "比较小时数": selection_time_count,
                    "差异小时数": _count_unique_time_points(selection_diff_df, "时间"),
                    "差异币种行数": len(diff_pairs_df),
                    "模块分数": selection_score,
                    "模块等级": grade_score(selection_score),
                    "摘要": selection_summary,
                }
            ]
        ),
        "当小时币种池对比": pd.DataFrame(
            [
                {
                    "差异小时数": len(hour_pool_compare_df),
                    "摘要": hour_pool_summary,
                }
            ]
        ),
        "因子值差异表": pd.DataFrame(
            [
                {
                    "差异明细行数": len(factor_diff_df),
                    "字段数": len(factor_display_df.columns),
                    "状态": "已生成" if not factor_display_df.empty else "无差异",
                    "摘要": factor_summary,
                }
            ]
        ),
        "缺失与告警区": alerts or ["当前未发现额外告警。"],
    }

    return {
        "strategy_name": config.strategy_name,
        "summary": {
            "策略名": config.strategy_name,
            "账户名": context.account_dir.parent.name,
            "总分": overall_score,
            "等级": overall_grade,
            "摘要": build_auto_summary(overall_score, overall_grade),
            "因子一致度": factor_consistency,
            "因子一致度等级": factor_consistency_grade,
            "因子一致度摘要": factor_consistency_summary,
            "总策略摘要": total_summary,
            "子策略摘要": substrategy_summary,
            "仓位摘要": ratio_summary,
            "选币摘要": selection_summary,
        },
        "sections": sections,
        "alerts": alerts,
        "tables": {
            "总策略资金曲线对比": total_curve_df,
            "子策略资金曲线对比": substrategy_curve_df,
            "仓位比例对比": ratio_compare_df,
            "子策略选币差异": selection_diff_df,
            "当小时币种池对比": hour_pool_compare_df,
            "因子值对比": factor_display_df,
            "评分汇总": score_summary_df,
        },
    }


def run_compare(project_root: Path, config: CompareConfig) -> Path:
    """执行最小可用的选币回测实盘对比并输出 HTML 报告。"""

    progress = (
        (lambda message: print(f"[选币对比] {message}", flush=True))
        if config.show_progress
        else None
    )
    _emit_progress(progress, f"解析目录: {config.strategy_name}")
    context = resolve_compare_context(project_root, config.strategy_name)
    payload = build_report_payload(context, config, progress=progress)
    _emit_progress(progress, "生成 HTML 报告")
    _emit_progress(progress, "写出报告文件")
    write_outputs(payload, context.output_dir, save_detail_csv=config.save_detail_csv)
    return context.output_dir / "选币回测实盘对比报告.html"


def _normalize_symbol(symbol: object) -> str:
    """统一币种比较口径。

    Args:
        symbol: 原始币种值，允许来自 `symbol`、`normalized_symbol` 或 `币种` 列。

    Returns:
        去掉中划线、去除首尾空白并转成大写后的标准币种字符串；空值返回空字符串。
    """

    if pd.isna(symbol):
        return ""
    return str(symbol).strip().upper().replace("-", "")


def _resolve_time_column(df: pd.DataFrame) -> str:
    """解析输入表中的时间列名。

    Args:
        df: 待解析的数据表。

    Returns:
        当前数据表使用的时间列名，优先 `时间`，其次 `candle_begin_time`。

    Raises:
        ValueError: 当输入表缺少可识别的时间列时抛出。
    """

    for column in ("时间", "candle_begin_time"):
        if column in df.columns:
            return column
    raise ValueError("输入数据缺少时间列")


def _resolve_symbol_column(df: pd.DataFrame) -> str:
    """解析输入表中的币种列名。

    Args:
        df: 待解析的数据表。

    Returns:
        当前数据表使用的币种列名，按比较场景常见列名顺序选择。

    Raises:
        ValueError: 当输入表缺少可识别的币种列时抛出。
    """

    for column in ("币种", "normalized_symbol", "symbol_norm", "symbol"):
        if column in df.columns:
            return column
    raise ValueError("输入数据缺少币种列")


def _filter_substrategy_rows(df: pd.DataFrame, strategy_name: str) -> pd.DataFrame:
    """按子策略名过滤输入数据。

    Args:
        df: 原始数据表。
        strategy_name: 目标子策略名。

    Returns:
        仅保留目标子策略的副本；若输入表没有策略列，则返回整表副本。
    """

    for column in ("子策略", "strategy"):
        if column in df.columns:
            return df[df[column] == strategy_name].copy()
    return df.copy()


def _resolve_substrategy_filter_value(
    backtest_df: pd.DataFrame,
    live_df: pd.DataFrame,
    fallback_name: str,
) -> str:
    """解析单一子策略过滤值。"""

    return _resolve_substrategy_filter_values(backtest_df, live_df, fallback_name)[0]



def _resolve_substrategy_filter_values(
    backtest_df: pd.DataFrame,
    live_df: pd.DataFrame,
    fallback_name: str,
) -> list[str]:
    """解析子策略选币结果里真正用于过滤的 strategy 值列表。

    Args:
        backtest_df: 回测选币结果表。
        live_df: 实盘选币结果表。
        fallback_name: 当数据里不存在 strategy 列时退回使用的目录名。

    Returns:
        实际参与过滤的 strategy 值列表；若表中没有 strategy 列，则返回仅包含目录名的列表。

    Raises:
        ValueError: 当回测与实盘的 strategy 集合没有交集时抛出。
    """

    candidate_sets: list[set[str]] = []
    for df in (backtest_df, live_df):
        if "strategy" not in df.columns:
            continue
        candidates = {str(value).strip() for value in df["strategy"].dropna() if str(value).strip()}
        if candidates:
            candidate_sets.append(candidates)

    if not candidate_sets:
        return [fallback_name]

    common_candidates = set.intersection(*candidate_sets)
    if not common_candidates:
        raise ValueError(f"子策略 {fallback_name} 的回测与实盘 strategy 值没有交集")
    return sorted(common_candidates)


def _format_symbol_pairs(pairs: set[tuple[str, int]]) -> str:
    """把 `(symbol, is_spot)` 集合格式化为报告展示字符串。

    Args:
        pairs: 币种与 spot/swap 类型的集合。

    Returns:
        以逗号拼接的展示字符串，例如 `BTCUSDT(spot),ETHUSDT(swap)`。
    """

    return ",".join(
        f"{symbol}({'spot' if int(is_spot) == 1 else 'swap'})"
        for symbol, is_spot in sorted(pairs)
    )


def _jaccard_similarity(left: set[tuple[str, int]], right: set[tuple[str, int]]) -> float:
    """计算两个选币集合的 Jaccard 一致度。

    Args:
        left: 左侧 `(标准币种, is_spot)` 集合。
        right: 右侧 `(标准币种, is_spot)` 集合。

    Returns:
        `|intersection| / |union|`；当双方都为空集合时返回 `1.0`。
    """

    union_count = len(left | right)
    if union_count == 0:
        return 1.0
    return len(left & right) / union_count


def compare_substrategy_selection(
    backtest_df: pd.DataFrame,
    live_df: pd.DataFrame,
    strategy_name: str,
    display_name: str | None = None,
    include_empty_hours: bool = False,
    all_times: list[object] | None = None,
) -> pd.DataFrame:
    """比较指定子策略在每个小时的选币差异。

    Args:
        backtest_df: 回测选币数据，至少包含时间、币种、`is_spot` 列，可选策略列。
        live_df: 实盘选币数据，至少包含时间、币种、`is_spot` 列，可选策略列。
        strategy_name: 目标过滤值，可来自目录名，也可来自真实 `strategy` 列。
        display_name: 报告中展示的子策略名；默认回退为 `strategy_name`。
        include_empty_hours: 是否把双方都没有选币的小时也保留下来，便于显式验证空集合语义。
        all_times: 显式指定要纳入比较的时间轴；默认使用回测与实盘的共同时间轴。

    Returns:
        仅包含发生差异的时间点的数据表，列为 `时间`、`子策略`、`回测仅有`、`实盘仅有`、
        `一致度`。当 `include_empty_hours=True` 时，双方都为空的小时也会返回一行，
        且一致度记为 1.0。
    """

    backtest = _filter_substrategy_rows(backtest_df, strategy_name)
    live = _filter_substrategy_rows(live_df, strategy_name)
    result_name = display_name or strategy_name
    time_col_backtest = _resolve_time_column(backtest if not backtest.empty else backtest_df)
    time_col_live = _resolve_time_column(live if not live.empty else live_df)
    symbol_col_backtest = _resolve_symbol_column(backtest if not backtest.empty else backtest_df)
    symbol_col_live = _resolve_symbol_column(live if not live.empty else live_df)

    if backtest.empty and live.empty and not all_times:
        return pd.DataFrame(columns=["时间", "子策略", "回测仅有", "实盘仅有", "一致度"])

    # 统一时间与 symbol/is_spot 口径，确保回测与实盘用完全一致的集合键比较。
    backtest = backtest.copy()
    live = live.copy()
    backtest["时间"] = _to_naive_time(backtest[time_col_backtest])
    live["时间"] = _to_naive_time(live[time_col_live])
    backtest["标准币种"] = backtest[symbol_col_backtest].map(_normalize_symbol)
    live["标准币种"] = live[symbol_col_live].map(_normalize_symbol)
    backtest["is_spot"] = backtest["is_spot"].astype(int)
    live["is_spot"] = live["is_spot"].astype(int)

    backtest_times = set(backtest["时间"].dropna())
    live_times = set(live["时间"].dropna())
    common_times = backtest_times & live_times
    if all_times is not None:
        all_times_sorted = sorted(set(_to_naive_time(pd.Series(list(all_times)))))
    else:
        all_times_sorted = sorted(common_times)
    result_rows: list[dict[str, object]] = []

    for time_key in all_times_sorted:
        backtest_pairs = {
            (symbol, int(is_spot))
            for symbol, is_spot in zip(
                backtest.loc[backtest["时间"] == time_key, "标准币种"],
                backtest.loc[backtest["时间"] == time_key, "is_spot"],
            )
            if symbol
        }
        live_pairs = {
            (symbol, int(is_spot))
            for symbol, is_spot in zip(
                live.loc[live["时间"] == time_key, "标准币种"],
                live.loc[live["时间"] == time_key, "is_spot"],
            )
            if symbol
        }

        backtest_only = backtest_pairs - live_pairs
        live_only = live_pairs - backtest_pairs
        if not backtest_only and not live_only and (backtest_pairs or live_pairs or not include_empty_hours):
            continue

        result_rows.append(
            {
                "时间": time_key,
                "子策略": result_name,
                "回测仅有": _format_symbol_pairs(backtest_only),
                "实盘仅有": _format_symbol_pairs(live_only),
                "一致度": _jaccard_similarity(backtest_pairs, live_pairs),
            }
        )

    return pd.DataFrame(
        result_rows, columns=["时间", "子策略", "回测仅有", "实盘仅有", "一致度"]
    )


def _resolve_quote_volume_column(columns: pd.Index) -> str | None:
    """解析最合适的成交额/计价成交量列名。

    Args:
        columns: DataFrame 的列名集合。

    Returns:
        命中的列名；若不存在可用列则返回 `None`。
    """

    for column in ("quote_volume", "quoteVolume", "成交额"):
        if column in columns:
            return column

    for column in columns:
        normalized = str(column).lower().replace("-", "_")
        if "quote" in normalized and "volume" in normalized:
            return str(column)
    return None


def _quote_volume_candidates(columns: pd.Index) -> list[str]:
    """列出可用于计价成交量回填的候选列。

    Args:
        columns: DataFrame 的列名集合。

    Returns:
        按优先级排序的候选列名列表，已去重。
    """

    ordered_candidates: list[str] = []
    for column in ("quote_volume", "quoteVolume", "成交额"):
        if column in columns:
            ordered_candidates.append(column)
    for column in columns:
        normalized = str(column).lower().replace("-", "_")
        if "quote" in normalized and "volume" in normalized and str(column) not in ordered_candidates:
            ordered_candidates.append(str(column))
    return ordered_candidates


def _prepare_factor_frame(
    factor_df: pd.DataFrame,
    factor_names: list[str],
) -> tuple[pd.DataFrame, pd.Series, pd.Series]:
    """标准化因子表并计算小时级币种数量。

    Args:
        factor_df: 原始因子数据表。
        factor_names: 需要参与对比的因子列名列表。

    Returns:
        三元组：
        - 标准化后的因子表，统一为 `时间`、`币种`、`is_spot` 以及行情/因子列。
        - 以 `时间` 为索引的当小时 spot 币种数量 Series。
        - 以 `时间` 为索引的当小时 swap 币种数量 Series。
    """

    if factor_df.empty:
        return (
            pd.DataFrame(
                columns=[
                    "时间",
                    "币种",
                    "is_spot",
                    "open",
                    "high",
                    "low",
                    "close",
                    "volume",
                    "quote_volume",
                    *factor_names,
                ]
            ),
            pd.Series(dtype="float64"),
            pd.Series(dtype="float64"),
        )

    time_col = _resolve_time_column(factor_df)
    symbol_col = _resolve_symbol_column(factor_df)
    result = factor_df.copy()
    result["时间"] = _to_naive_time(result[time_col])
    result["币种"] = result[symbol_col].map(_normalize_symbol)
    result["is_spot"] = result["is_spot"].astype(int)

    # 行情列统一成固定字段名，后续才能稳定地按来源侧回填。
    for market_column in ("open", "high", "low", "close", "volume"):
        if market_column not in result.columns:
            result[market_column] = pd.NA
    quote_volume_col = _resolve_quote_volume_column(factor_df.columns)
    if quote_volume_col is None:
        result["quote_volume"] = pd.NA
    else:
        # 同一张表可能同时混用 quote_volume / quoteVolume / 成交额，需要逐行兜底。
        result["quote_volume"] = result[quote_volume_col]
        for fallback_column in _quote_volume_candidates(factor_df.columns):
            if fallback_column == quote_volume_col:
                continue
            result["quote_volume"] = result["quote_volume"].fillna(result[fallback_column])

    for factor_name in factor_names:
        if factor_name not in result.columns:
            result[factor_name] = pd.NA

    result = result[
        [
            "时间",
            "币种",
            "is_spot",
            "open",
            "high",
            "low",
            "close",
            "volume",
            "quote_volume",
            *factor_names,
        ]
    ].drop_duplicates(subset=["时间", "币种", "is_spot"])

    hour_spot_symbol_count = result[result["is_spot"] == 1].groupby("时间")["币种"].nunique()
    hour_swap_symbol_count = result[result["is_spot"] == 0].groupby("时间")["币种"].nunique()
    return result, hour_spot_symbol_count, hour_swap_symbol_count


def enrich_factor_diff_rows(
    diff_pairs_df: pd.DataFrame,
    backtest_factor_df: pd.DataFrame,
    live_factor_df: pd.DataFrame,
    factor_names: list[str],
) -> pd.DataFrame:
    """为差异币种行补充行情字段与回测/实盘因子值。

    Args:
        diff_pairs_df: 差异币种行，至少包含 `时间`、`币种`、`is_spot`、`来源` 列。
        backtest_factor_df: 回测侧因子数据。
        live_factor_df: 实盘侧因子数据。
        factor_names: 需要补充的因子名列表。

    Returns:
        在原始差异行基础上补充小时级 spot/swap 币种数量、`回测_close`、`实盘_close`，
        以及 `回测_<factor>` / `实盘_<factor>` 列后的新 DataFrame。
    """

    leading_columns = [column for column in diff_pairs_df.columns if column != "当小时币种池差异明细"]
    factor_columns = [name for factor in factor_names for name in (f"回测_{factor}", f"实盘_{factor}")]
    output_columns = [
        *leading_columns,
        "回测_spot_当小时币种数量",
        "实盘_spot_当小时币种数量",
        "回测_swap_当小时币种数量",
        "实盘_swap_当小时币种数量",
        "当小时币种池差异明细",
        "回测_close",
        "实盘_close",
        *factor_columns,
    ]
    if diff_pairs_df.empty:
        return pd.DataFrame(columns=output_columns)

    (
        backtest_prepared,
        backtest_spot_hour_counts,
        backtest_swap_hour_counts,
    ) = _prepare_factor_frame(backtest_factor_df, factor_names)
    (
        live_prepared,
        live_spot_hour_counts,
        live_swap_hour_counts,
    ) = _prepare_factor_frame(live_factor_df, factor_names)
    hour_symbol_pool_diff = _build_hour_symbol_pool_diff_detail(backtest_prepared, live_prepared)

    result = diff_pairs_df.copy()
    result["时间"] = pd.to_datetime(result["时间"])
    result["币种"] = result["币种"].map(_normalize_symbol)
    result["is_spot"] = result["is_spot"].astype(int)

    backtest_factor_columns = ["时间", "币种", "is_spot", *factor_names]
    live_factor_columns = ["时间", "币种", "is_spot", *factor_names]
    result = result.merge(
        backtest_prepared[backtest_factor_columns].rename(
            columns={factor: f"回测_{factor}" for factor in factor_names}
        ),
        on=["时间", "币种", "is_spot"],
        how="left",
    )
    result = result.merge(
        live_prepared[live_factor_columns].rename(
            columns={factor: f"实盘_{factor}" for factor in factor_names}
        ),
        on=["时间", "币种", "is_spot"],
        how="left",
    )

    backtest_market = backtest_prepared[["时间", "币种", "is_spot", "close"]].rename(
        columns={"close": "回测_close"}
    )
    live_market = live_prepared[["时间", "币种", "is_spot", "close"]].rename(
        columns={"close": "实盘_close"}
    )
    result = result.merge(backtest_market, on=["时间", "币种", "is_spot"], how="left")
    result = result.merge(live_market, on=["时间", "币种", "is_spot"], how="left")

    # 差异来源决定“当前行”应该展示哪一侧的市场数据与小时币种数量。
    result["回测_spot_当小时币种数量"] = result["时间"].map(backtest_spot_hour_counts).fillna(0)
    result["实盘_spot_当小时币种数量"] = result["时间"].map(live_spot_hour_counts).fillna(0)
    result["回测_swap_当小时币种数量"] = result["时间"].map(backtest_swap_hour_counts).fillna(0)
    result["实盘_swap_当小时币种数量"] = result["时间"].map(live_swap_hour_counts).fillna(0)
    result["当小时币种池差异明细"] = result["时间"].map(hour_symbol_pool_diff).fillna("回测仅有: 无; 实盘仅有: 无")

    return result[output_columns].sort_values(["时间", "币种", "is_spot"]).reset_index(drop=True)


def cli() -> None:
    """命令行入口。"""

    parser = argparse.ArgumentParser(description="生成选币回测实盘对比报告")
    parser.add_argument("--project-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--strategy-name", default="spread")
    parser.add_argument("--save-detail-csv", action="store_true")
    parser.add_argument("--utc-offset", type=int, default=8)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    try:
        report_path = run_compare(
            project_root=args.project_root,
            config=CompareConfig(
                strategy_name=args.strategy_name,
                save_detail_csv=args.save_detail_csv,
                utc_offset=args.utc_offset,
                show_progress=not args.quiet,
            ),
        )
    except ValueError as exc:
        print(f"生成失败：{exc}")
        raise SystemExit(1) from exc
    print(f"报告已生成：{report_path}")


def main(
    strategy_name: str,
    save_detail_csv: bool = False,
    project_root: Path | None = None,
    utc_offset: int = 8,
    show_progress: bool = True,
) -> None:
    """脚本调用入口。

    Args:
        strategy_name: 回测策略名称，对应 `data/选币对比/<strategy_name>`。
        save_detail_csv: 是否额外导出 CSV 明细。
        project_root: 项目根目录；为空时默认取当前脚本上两级目录。
        utc_offset: 实盘账户资金数据相对 UTC0 的本地时差。
    """

    # 网页版触发时会通过环境变量传入 strategy_name；本地 __main__ 调用时走传入参数
    env_strategy = os.environ.get("COIN_COMPARE_STRATEGY_NAME")
    if env_strategy:
        strategy_name = env_strategy

    resolved_project_root = project_root or Path(__file__).resolve().parents[1]
    try:
        report_path = run_compare(
            project_root=resolved_project_root,
            config=CompareConfig(
                strategy_name=strategy_name,
                save_detail_csv=save_detail_csv,
                utc_offset=utc_offset,
                show_progress=show_progress,
            ),
        )
    except ValueError as exc:
        print(f"生成失败：{exc}")
        raise SystemExit(1) from exc
    print(f"报告已生成：{report_path}")


def _df_to_records(df) -> list:
    """把 DataFrame 转成 JSON 可序列化的 records。

    - 空或 None → []
    - datetime 列 → "YYYY-MM-DD HH:MM:SS"
    - NaN/NaT → None
    """

    if not isinstance(df, pd.DataFrame) or df.empty:
        return []
    frame = df.copy()
    datetime_cols = frame.select_dtypes(include=["datetime64[ns]", "datetimetz"]).columns
    for col in datetime_cols:
        frame[col] = frame[col].dt.strftime("%Y-%m-%d %H:%M:%S")
    # 注意：必须先 astype(object)，否则 float 列里的 NaN 在 .where(..., None) 后
    # 仍然是 NaN（pandas 会保留原始 dtype），不会变成 Python 的 None。
    return frame.astype(object).where(pd.notna(frame), None).to_dict(orient="records")


def _section_to_json(value):
    """sections[] 值转 JSON：1 行 DF → dict；多行 DF → list；list 原样。"""

    if isinstance(value, pd.DataFrame):
        records = _df_to_records(value)
        return records[0] if len(records) == 1 else records
    if isinstance(value, (list, tuple, set)):
        return list(value)
    return value


def _extract_common_time_range(total_curve_df) -> dict:
    """从 tables["总策略资金曲线对比"] 抽取 common_time_range。

    刻意不从 sections 里拿共同开始/共同结束：后者走 _format_time_text 只到分钟
    ("YYYY-MM-DD HH:MM")，和其他 JSON 里秒级时间字符串不同构，字符串字典序比较会错。
    此处统一从 Timestamp 列走 strftime，确保和 _df_to_records 产出的时间字符串完全同构。
    """

    if not isinstance(total_curve_df, pd.DataFrame) or total_curve_df.empty:
        return {"start": None, "end": None}
    if "candle_begin_time" not in total_curve_df.columns:
        return {"start": None, "end": None}
    series = pd.to_datetime(total_curve_df["candle_begin_time"]).dropna()
    if series.empty:
        return {"start": None, "end": None}
    return {
        "start": series.iloc[0].strftime("%Y-%m-%d %H:%M:%S"),
        "end":   series.iloc[-1].strftime("%Y-%m-%d %H:%M:%S"),
    }


def _dump_json(path: Path, data) -> None:
    """统一的 JSON 落盘：中文不转义，datetime 兜底走 default=str。"""

    path.write_text(
        json.dumps(data, ensure_ascii=False, default=str),
        encoding="utf-8",
    )


def _json_key_for(key: object) -> str:
    """把内部字段名映射成对前端更友好的英文 key。"""

    text = str(key)
    if text in JSON_KEY_MAP:
        return JSON_KEY_MAP[text]
    for prefix, replacement in JSON_KEY_RULES:
        if text.startswith(prefix):
            return replacement + text[len(prefix):]
    return text


def _jsonify_keys(value):
    """递归地把 dict/list 里的中文 key 转成英文 key。"""

    if isinstance(value, dict):
        return {_json_key_for(key): _jsonify_keys(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_jsonify_keys(item) for item in value]
    return value


def _write_json_key_mapping(output_dir: Path) -> None:
    """输出 JSON key 中英文对照表。"""

    lines = [
        "# JSON Key Mapping",
        "",
        "| 中文字段 | 英文字段 |",
        "|---|---|",
    ]
    for chinese_key, english_key in JSON_KEY_MAP.items():
        lines.append(f"| {chinese_key} | {english_key} |")
    lines.extend(
        [
            "",
            "## Prefix Rules",
            "",
            "| 中文规则 | 英文规则 |",
            "|---|---|",
        ]
    )
    for chinese_prefix, english_prefix in JSON_KEY_RULES:
        lines.append(f"| {chinese_prefix}<字段名> | {english_prefix}<field_name> |")
    (output_dir / "json_key_mapping.md").write_text("\n".join(lines), encoding="utf-8")


# =========================================
# 选币对比网页版 payload 切片（2026-04-08 重构）
# 参考: config-master-position/docs/superpowers/specs/2026-04-08-coin-compare-api-design.md
# 关键形状：
#   - head.json common_time_range 是 1h 粒度的时间 list（保留分钟偏移）
#   - curves/ratio 里的 sub_strategies 是 list[{name, time, ...}]（非 dict-by-name）
#   - selection/factor 返回 {diff_count_series|impact_rank, detail}，detail 是 records
#   - factor.detail 是 long-format（每个 factor 一行），impact_rank 只统计 delta != 0
#   - hour_pool.json 是 {detail: [...]}
# =========================================

# factor wide-format 里不属于"因子"的 `回测_<x>` / `实盘_<x>` 后缀，扫描时要剔除掉
_NON_FACTOR_PAIR_SUFFIXES = frozenset({
    "close",
    "spot_当小时币种数量",
    "swap_当小时币种数量",
})

# 细粒度子策略名的分隔符。`_load_selection_inputs` 在同一个 strategy_dir
# 下存在多个内部 filter_value 时，会把 子策略 字段扩展成 "父名 | 成分名"
# （line 2191 附近）。但 curves / ratio / head 的粒度是粗粒度（只有父名），
# 为保持 6 份 JSON 的粒度一致，在 selection / factor 落盘前要把 " | " 之后
# 的细粒度后缀剥掉，避免前端从 /sub_strategies 拿到的父名在 selection /
# factor 接口上查不到（2026-04-09 回归守护）。
_SUB_STRATEGY_COMPOSITE_SEPARATOR = " | "


def _coarsen_sub_strategy(name: object) -> object:
    """把 "父名 | 成分名" 形态的子策略名归一化为父名；无分隔符时原样返回。

    非字符串输入（None / NaN 等）也原样返回，保持调用方的错误路径可见。
    """
    if not isinstance(name, str):
        return name
    idx = name.find(_SUB_STRATEGY_COMPOSITE_SEPARATOR)
    if idx < 0:
        return name
    return name[:idx]


def _component_of_sub_strategy(name: object) -> str | None:
    """取 "父名 | 成分名" 形态里的成分名（` | ` 之后的部分）；

    - 无分隔符的单成分子策略 → None
    - 非字符串输入（None / NaN 等）→ None
    - 若有多个 " | " 分隔符，只按**第一个**切分，保留剩余部分给 component

    设计目的：粗粒度 sub_strategy 用来聚合，component 用来在 detail 行里保留可追溯信息。
    """
    if not isinstance(name, str):
        return None
    idx = name.find(_SUB_STRATEGY_COMPOSITE_SEPARATOR)
    if idx < 0:
        return None
    return name[idx + len(_SUB_STRATEGY_COMPOSITE_SEPARATOR):]


def _hourly_base_minute(total_curve_df: pd.DataFrame) -> int | None:
    """返回总策略 candle_begin_time 首个非空时间戳的分钟值。

    数据的分钟偏移可能不是 00 而是 05/10/15/20 等，必须保留它才能对齐 1h 步长。
    空 DF / 无 candle_begin_time 列 / 全 NaT 都返回 None。
    """
    if not isinstance(total_curve_df, pd.DataFrame) or total_curve_df.empty:
        return None
    if "candle_begin_time" not in total_curve_df.columns:
        return None
    series = pd.to_datetime(total_curve_df["candle_begin_time"]).dropna()
    if series.empty:
        return None
    return int(series.iloc[0].minute)


def _build_hourly_time_list(total_curve_df: pd.DataFrame) -> list[str]:
    """从总策略曲线抽稀出 1h 粒度的时间字符串 list。

    规则：取 `candle_begin_time[0].minute` 作为基准，筛选 dt.minute == 基准分钟的行。
    数据默认 30min 或更细粒度采样，按分钟过滤相当于按 1h 步长抽稀。
    """
    base_minute = _hourly_base_minute(total_curve_df)
    if base_minute is None:
        return []
    series = pd.to_datetime(total_curve_df["candle_begin_time"]).dropna()
    hourly = series[series.dt.minute == base_minute]
    return hourly.dt.strftime("%Y-%m-%d %H:%M:%S").tolist()


def _df_time_column(df: pd.DataFrame, col: str = "candle_begin_time") -> list[str]:
    """把 datetime 列转成 'YYYY-MM-DD HH:MM:SS' 字符串 list；空列返回 []。"""
    if not isinstance(df, pd.DataFrame) or df.empty or col not in df.columns:
        return []
    parsed = pd.to_datetime(df[col])
    return [
        None if pd.isna(ts) else ts.strftime("%Y-%m-%d %H:%M:%S")
        for ts in parsed
    ]


def _df_column_values(df: pd.DataFrame, col: str) -> list:
    """提取 DataFrame 单列为 list，NaN/NaT → None。"""
    if not isinstance(df, pd.DataFrame) or df.empty or col not in df.columns:
        return []
    series = df[col]
    return series.astype(object).where(pd.notna(series), None).tolist()


def _build_curve_dict(df: pd.DataFrame, columns: dict[str, str]) -> dict:
    """把曲线 DF 转成 ECharts 列式格式。

    Args:
        df: 曲线 DataFrame（至少含 candle_begin_time 列）
        columns: {源列名: 输出 key}

    Returns:
        {"time": [...], "<out_key_1>": [...], "<out_key_2>": [...], ...}
        缺失的源列在输出里会对应空 list。
    """
    result: dict = {"time": _df_time_column(df)}
    for src_col, out_key in columns.items():
        result[out_key] = _df_column_values(df, src_col)
    return result


def _build_sub_strategy_curve_list(
    df: pd.DataFrame,
    columns: dict[str, str],
) -> list[dict]:
    """按 `子策略` 分组把 DF 切成 list[{name, time, ...}]。

    用于 curves.sub_strategies 和 ratio.sub_strategies。列顺序：name 在前，
    其余按 columns 参数顺序。
    """
    if not isinstance(df, pd.DataFrame) or df.empty or "子策略" not in df.columns:
        return []
    items: list[dict] = []
    for name, group in df.groupby("子策略", sort=True):
        item: dict = {"name": str(name)}
        item.update(_build_curve_dict(group, columns))
        items.append(item)
    return items


def _build_sub_strategy_curves_overview(
    substrategy_curve_df: pd.DataFrame,
    substrategy_score_df: pd.DataFrame,
    hourly_time_list: list[str],
) -> dict:
    """构造 head.sub_strategy_curves_overview。

    时间轴与 head.common_time_range 共用（1h 粒度，保留分钟偏移）；
    每个子策略的 excess_nav 按该时间轴 reindex，缺失点填 None。
    """
    base_result = {"time": list(hourly_time_list), "items": []}
    if not hourly_time_list or not isinstance(substrategy_curve_df, pd.DataFrame) or substrategy_curve_df.empty:
        return base_result
    if "子策略" not in substrategy_curve_df.columns or "candle_begin_time" not in substrategy_curve_df.columns:
        return base_result

    base_minute = pd.Timestamp(hourly_time_list[0]).minute

    # 评分信息查找表：从 sections["子策略资金曲线对比"] 按子策略聚合 score / grade / summary
    info_map: dict[str, dict] = {}
    if isinstance(substrategy_score_df, pd.DataFrame) and not substrategy_score_df.empty \
            and "子策略" in substrategy_score_df.columns:
        for _, row in substrategy_score_df.iterrows():
            sub_name = row.get("子策略")
            score_val = row.get("分数")
            grade_val = row.get("等级")
            summary_val = row.get("摘要")
            info_map[str(sub_name)] = {
                "score": None if pd.isna(score_val) else float(score_val),
                "grade": None if grade_val is None or (isinstance(grade_val, float) and pd.isna(grade_val)) else str(grade_val),
                "summary": None if summary_val is None or (isinstance(summary_val, float) and pd.isna(summary_val)) else str(summary_val),
            }

    empty_info = {"score": None, "grade": None, "summary": None}

    items: list[dict] = []
    for name, group in substrategy_curve_df.groupby("子策略", sort=True):
        parsed = pd.to_datetime(group["candle_begin_time"])
        mask = parsed.dt.minute == base_minute
        hourly_times = parsed[mask]
        if "超额曲线" in group.columns:
            excess_values = group.loc[mask, "超额曲线"]
        else:
            excess_values = pd.Series([None] * int(mask.sum()))
        # time → excess 映射（用于 reindex 对齐到 hourly_time_list）
        time_to_excess: dict[str, object] = {}
        for ts, val in zip(hourly_times, excess_values):
            time_to_excess[ts.strftime("%Y-%m-%d %H:%M:%S")] = (None if pd.isna(val) else float(val))
        excess_aligned = [time_to_excess.get(t) for t in hourly_time_list]
        info = info_map.get(str(name), empty_info)
        items.append({
            "name": str(name),
            "score": info["score"],
            "grade": info["grade"],
            "summary": info["summary"],
            "excess_nav": excess_aligned,
        })
    return {"time": list(hourly_time_list), "items": items}


def _build_selection_payload(tables: dict) -> dict:
    """构造 selection.json：diff_count_series + detail。

    diff_count_series.total.count[i] = 该时间点所有子策略 count(回测仅有) + count(实盘仅有) 之和
    diff_count_series.sub_strategies[i] 是每个子策略在相同时间轴上的分项计数
    detail 是原始 records（英文 key），保留 consistency 字段

    注意：子策略名会在入口处经 `_coarsen_sub_strategy` 归一化到粗粒度父名，
    和 curves / ratio / head 的粒度保持一致；同一 (time, 父名) 下的多条细粒度
    成分行在 detail 里保留为多行，在 diff_count_series 里按父名聚合相加。
    """
    selection_df = tables.get("子策略选币差异")
    empty_payload = {
        "diff_count_series": {
            "total": {"time": [], "count": []},
            "sub_strategies": [],
        },
        "detail": [],
    }
    if not isinstance(selection_df, pd.DataFrame) or selection_df.empty:
        return empty_payload
    if "时间" not in selection_df.columns:
        return empty_payload

    df = selection_df.copy()
    # 关键：归一化 子策略 列到粗粒度父名（同时影响 diff_count_series 聚合与 detail 输出），
    # 同时派生 成分策略 列保留 " | " 后的细粒度成分名（单成分场景为 None），供 detail 溯源
    if "子策略" in df.columns:
        original_sub = df["子策略"]
        df["子策略"] = original_sub.map(_coarsen_sub_strategy)
        df["成分策略"] = original_sub.map(_component_of_sub_strategy)
    df["__time_str"] = pd.to_datetime(df["时间"]).dt.strftime("%Y-%m-%d %H:%M:%S")
    backtest_count = df["回测仅有"].map(_count_diff_symbols) if "回测仅有" in df.columns else 0
    live_count = df["实盘仅有"].map(_count_diff_symbols) if "实盘仅有" in df.columns else 0
    df["__count"] = (
        pd.Series(backtest_count, index=df.index).fillna(0).astype(int)
        + pd.Series(live_count, index=df.index).fillna(0).astype(int)
    )

    unique_times = sorted(df["__time_str"].dropna().unique().tolist())
    total_counts = df.groupby("__time_str")["__count"].sum()
    total_series = {
        "time": unique_times,
        "count": [int(total_counts.get(t, 0)) for t in unique_times],
    }

    sub_items: list[dict] = []
    if "子策略" in df.columns:
        for name in sorted({str(n) for n in df["子策略"].dropna().unique()}):
            sub_df = df[df["子策略"].astype(str) == name]
            sub_counts = sub_df.groupby("__time_str")["__count"].sum()
            sub_items.append({
                "name": name,
                "time": unique_times,
                "count": [int(sub_counts.get(t, 0)) for t in unique_times],
            })

    # detail: 从已归一化的 df 出发（包含 __time_str/__count 辅助列），
    # drop 辅助列后转 records + 翻译为英文 key
    detail_df = df.drop(columns=["__time_str", "__count"], errors="ignore")
    detail_records = _jsonify_keys(_df_to_records(detail_df))

    return {
        "diff_count_series": {
            "total": total_series,
            "sub_strategies": sub_items,
        },
        "detail": detail_records,
    }


def _extract_factor_names_from_wide(df: pd.DataFrame) -> list[str]:
    """从 factor_display_df 的宽表里识别出共有的因子名（剔除 close/池子计数）。"""
    if not isinstance(df, pd.DataFrame) or df.empty:
        return []
    backtest = {
        c[len("回测_"):]
        for c in df.columns
        if c.startswith("回测_") and c[len("回测_"):] not in _NON_FACTOR_PAIR_SUFFIXES
    }
    live = {
        c[len("实盘_"):]
        for c in df.columns
        if c.startswith("实盘_") and c[len("实盘_"):] not in _NON_FACTOR_PAIR_SUFFIXES
    }
    return sorted(backtest & live)


def _safe_str_or_none(value: object) -> str | None:
    """把可能为 NaN 的字段归一成 str 或 None。"""
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return str(value)


def _factor_long_format(factor_display_df: pd.DataFrame, factor_names: list[str]) -> list[dict]:
    """把 factor 宽表 pivot 成长格式：每个 (time, sub_strategy, symbol, factor) 一行。

    子策略名在此处拆分：
    - `sub_strategy` 字段固定为粗粒度父名（用于聚合与前端粒度对齐）
    - `component` 字段保留 ` | ` 后的细粒度成分名（无分隔符的单成分源行 → None）
    """
    if not isinstance(factor_display_df, pd.DataFrame) or factor_display_df.empty or not factor_names:
        return []
    rows: list[dict] = []
    for _, row in factor_display_df.iterrows():
        raw_time = row.get("时间")
        if raw_time is None or (not isinstance(raw_time, pd.Timestamp) and pd.isna(raw_time)):
            time_str: str | None = None
        else:
            time_str = pd.Timestamp(raw_time).strftime("%Y-%m-%d %H:%M:%S")
        raw_sub = row.get("子策略")
        sub_strategy = _safe_str_or_none(_coarsen_sub_strategy(raw_sub))
        component = _component_of_sub_strategy(raw_sub)
        symbol = _safe_str_or_none(row.get("币种"))
        for factor in factor_names:
            bt_raw = row.get(f"回测_{factor}")
            lv_raw = row.get(f"实盘_{factor}")
            bt_val = None if bt_raw is None or pd.isna(bt_raw) else float(bt_raw)
            lv_val = None if lv_raw is None or pd.isna(lv_raw) else float(lv_raw)
            delta = None if (bt_val is None or lv_val is None) else (lv_val - bt_val)
            rows.append({
                "time": time_str,
                "sub_strategy": sub_strategy,
                "component": component,
                "symbol": symbol,
                "factor": factor,
                "backtest_value": bt_val,
                "live_value": lv_val,
                "delta": delta,
            })
    return rows


def _impact_rank_top5(long_rows: list[dict]) -> dict:
    """统计存在差异的行，按 factor 分组计数，取 top5。

    差异判定：delta != 0，或一侧有值另一侧缺失（delta 为 None 但非双方皆空）。
    """
    counts: dict[str, int] = {}
    for row in long_rows:
        delta = row.get("delta")
        if delta is not None and delta == 0:
            continue
        if delta is None:
            # 双方都无值 → 无差异，跳过
            if row.get("backtest_value") is None and row.get("live_value") is None:
                continue
        factor_name = row.get("factor")
        if not factor_name:
            continue
        counts[factor_name] = counts.get(factor_name, 0) + 1
    # 按次数降序，次数相同时按 factor 名字典序升序，保证稳定输出
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:5]
    return {
        "factor": [k for k, _ in ordered],
        "diff_count": [v for _, v in ordered],
    }


def _build_factor_payload(tables: dict) -> dict:
    """构造 factor.json：impact_rank.total/sub_strategies + long-format detail。

    子策略名归一化（父名）和 component 提取都在 `_factor_long_format` 内部完成。
    """
    factor_df = tables.get("因子值对比")
    if not isinstance(factor_df, pd.DataFrame):
        factor_df = pd.DataFrame()

    factor_names = _extract_factor_names_from_wide(factor_df)
    long_rows = _factor_long_format(factor_df, factor_names)

    total_impact = _impact_rank_top5(long_rows)

    # 按 sub_strategy 分组构造 impact_rank.sub_strategies
    by_sub: dict[str, list[dict]] = {}
    for row in long_rows:
        sub = row.get("sub_strategy")
        if not sub:
            continue
        by_sub.setdefault(sub, []).append(row)
    sub_items: list[dict] = []
    for name in sorted(by_sub.keys()):
        item: dict = {"name": name}
        item.update(_impact_rank_top5(by_sub[name]))
        sub_items.append(item)

    return {
        "impact_rank": {
            "total": total_impact,
            "sub_strategies": sub_items,
        },
        "detail": long_rows,
    }


def _build_hour_pool_payload(tables: dict) -> dict:
    """构造 hour_pool.json：{detail: [...]}"""
    hour_pool_df = tables.get("当小时币种池对比")
    records = _jsonify_keys(_df_to_records(hour_pool_df))
    return {"detail": records}


def _build_head_payload(
    tables: dict,
    sections: dict,
    summary: dict,
    alerts: list,
    hourly_time_list: list[str],
) -> dict:
    """构造 head.json：顶部 KPI + scores + sub_strategy_curves_overview。"""
    score_summary_df = tables.get("评分汇总")
    substrategy_curve_df = tables.get("子策略资金曲线对比")
    substrategy_score_df = sections.get("子策略资金曲线对比")

    scores = _jsonify_keys(_df_to_records(score_summary_df))
    sub_curves_overview = _build_sub_strategy_curves_overview(
        substrategy_curve_df if isinstance(substrategy_curve_df, pd.DataFrame) else pd.DataFrame(),
        substrategy_score_df if isinstance(substrategy_score_df, pd.DataFrame) else pd.DataFrame(),
        hourly_time_list,
    )

    overall_score = summary.get("总分")
    if overall_score is not None and not isinstance(overall_score, str):
        try:
            if pd.isna(overall_score):
                overall_score = None
        except (TypeError, ValueError):
            pass

    return {
        "strategy_name": summary.get("策略名"),
        "account_name": summary.get("账户名"),
        "common_points": len(hourly_time_list),
        "common_time_range": list(hourly_time_list),
        "overall_score": overall_score,
        "grade": summary.get("等级"),
        "summary": summary.get("摘要"),
        "scores": scores,
        "sub_strategy_curves_overview": sub_curves_overview,
        "alerts": list(alerts or []),
    }


def _write_web_json_slices(report_payload: dict, output_dir: Path) -> None:
    """把 report_payload 切成 6 份 JSON，供选币对比菜单消费。

    6 份文件：head / curves / ratio / selection / factor / hour_pool。
    为保证一致性（head.json 存在即代表全部 JSON 已就位），head.json 必须最后写。
    """
    tables = report_payload.get("tables", {}) or {}
    sections = report_payload.get("sections", {}) or {}
    summary = report_payload.get("summary", {}) or {}
    alerts = report_payload.get("alerts", []) or []

    hourly_time_list = _build_hourly_time_list(tables.get("总策略资金曲线对比"))

    curves = _build_curves_payload(tables)
    ratio = _build_ratio_payload(tables)
    selection = _build_selection_payload(tables)
    factor = _build_factor_payload(tables)
    hour_pool = _build_hour_pool_payload(tables)
    head = _build_head_payload(tables, sections, summary, alerts, hourly_time_list)

    _dump_json(output_dir / "curves.json", curves)
    _dump_json(output_dir / "ratio.json", ratio)
    _dump_json(output_dir / "selection.json", selection)
    _dump_json(output_dir / "factor.json", factor)
    _dump_json(output_dir / "hour_pool.json", hour_pool)

    # head.json 必须最后写，作为"全部 JSON 已就位"的原子信号
    _write_json_key_mapping(output_dir)
    _dump_json(output_dir / "head.json", head)


def _build_curves_payload(tables: dict) -> dict:
    """构造 curves.json：total + sub_strategies list。"""
    total_curve_df = tables.get("总策略资金曲线对比")
    substrategy_curve_df = tables.get("子策略资金曲线对比")

    total = _build_curve_dict(
        total_curve_df if isinstance(total_curve_df, pd.DataFrame) else pd.DataFrame(),
        {
            "回测净值": "backtest_nav",
            "基金净值法实盘净值": "live_nav",
            "超额曲线": "excess_nav",
        },
    )
    sub_strategies = _build_sub_strategy_curve_list(
        substrategy_curve_df if isinstance(substrategy_curve_df, pd.DataFrame) else pd.DataFrame(),
        {
            "回测净值": "backtest_nav",
            "实盘净值": "live_nav",
            "超额曲线": "excess_nav",
        },
    )
    return {"total": total, "sub_strategies": sub_strategies}


def _build_ratio_payload(tables: dict) -> dict:
    """构造 ratio.json：只有 sub_strategies 维度，没有 total（脚本数据本身无"总仓位"曲线）。"""
    ratio_df = tables.get("仓位比例对比")
    sub_strategies = _build_sub_strategy_curve_list(
        ratio_df if isinstance(ratio_df, pd.DataFrame) else pd.DataFrame(),
        {
            "回测仓位比例": "backtest_ratio",
            "实盘仓位比例": "live_ratio",
            "超额曲线": "excess_ratio",
        },
    )
    return {"sub_strategies": sub_strategies}


if __name__ == "__main__":
    # 回测策略名称
    # 要求文件存放的位置必须在：data/选币对比/{backtest_name}
    # 脚本会自动去 `data/选币对比` 读取文件进行比较
    backtest_name = '沧浪亭'
    main(backtest_name)

    # cli()
