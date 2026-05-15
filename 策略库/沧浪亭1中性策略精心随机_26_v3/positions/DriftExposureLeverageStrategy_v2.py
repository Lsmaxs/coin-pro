"""
执行顺序：
0. init_time 之前：权重全为 0
0b. init_time 时刻：权重重置为 cap_ratios
1. 漂移计算（组合收益率公式）
2. 同侧内部锁比例
3. 敞口约束
3b. 基于杠杆率的二次敞口约束（杠杆偏低时收紧敞口，只加仓不减仓）
4. 杠杆上下限约束
5. 全组合冻结保护：沿用空头侧触发条件，一旦触发，多空两侧都恢复为漂移后的自然权重
   触发后持续冻结 short_freeze_duration_hours 个小时（默认=1）

"""
import numpy as np
import pandas as pd

from core.model.strategy_config import PosStrategyConfig

EPS = 1e-12


def _check_mixed_long_short_strategy(stg_conf: PosStrategyConfig) -> None:
    strategy_cfg_list = getattr(stg_conf, 'strategy_cfg_list', None)
    if not strategy_cfg_list:
        return

    print(f"策略列表长度: {len(strategy_cfg_list)}")
    for idx, cfg in enumerate(strategy_cfg_list):
        print(f"策略{idx}: {cfg.name}， {cfg.original_name}")

        path = cfg.get_result_folder() / '资金曲线_再择时.csv'
        path2 = cfg.get_result_folder() / '资金曲线.csv'
        if path.exists():
            equity_df = pd.read_csv(path, encoding='utf-8-sig', parse_dates=['candle_begin_time'])
        elif path2.exists():
            equity_df = pd.read_csv(path2, encoding='utf-8-sig', parse_dates=['candle_begin_time'])
        else:
            raise FileNotFoundError(f'未找到资金曲线文件: {path} 或 {path2}')

        required_cols = {'long_pos_value', 'short_pos_value'}
        if not required_cols.issubset(equity_df.columns):
            raise ValueError(f'策略 `{cfg.name}` 资金曲线缺少列: {required_cols}')

        has_long = (equity_df['long_pos_value'] > 0).any()
        has_short = (equity_df['short_pos_value'] > 0).any()
        if has_long and has_short:
            raise ValueError(
                '=====配置的策略中不能出现多空策略，需要将多头和空头分离开=====\n'
                f'问题策略: {cfg.name} ({cfg.original_name})'
            )


def _parse_bool(value, name: str, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        v = value.strip().lower()
        if v in {'1', 'true', 't', 'yes', 'y', 'on'}:
            return True
        if v in {'0', 'false', 'f', 'no', 'n', 'off'}:
            return False
    raise ValueError(f'参数 `{name}` 必须是布尔值')


def _parse_optional_float(value, name: str):
    if value is None:
        return None
    if isinstance(value, str):
        value = float(value.strip())
    if isinstance(value, (int, float)):
        value = float(value)
    else:
        raise ValueError(f'参数 `{name}` 必须是数字')
    if not np.isfinite(value):
        raise ValueError(f'参数 `{name}` 不能是 NaN 或 Inf')
    return value


def _parse_optional_positive_float(value, name: str):
    value = _parse_optional_float(value, name)
    if value is None:
        return None
    if value <= 0:
        raise ValueError(f'参数 `{name}` 必须是正数')
    return value


def _parse_exposure_bound(value, name: str, default: float) -> float:
    if value is None:
        value = default
    if isinstance(value, str):
        value = float(value.strip())
    if isinstance(value, (int, float)):
        value = float(value)
    else:
        raise ValueError(f'参数 `{name}` 必须是数字')
    if not np.isfinite(value):
        raise ValueError(f'参数 `{name}` 不能是 NaN 或 Inf')
    if value < -1 or value > 1:
        raise ValueError(f'参数 `{name}` 必须在 [-1, 1] 之间')
    return value


def _sanitize_weights(w: np.ndarray) -> np.ndarray:
    w = np.asarray(w, dtype=float).copy()
    w[~np.isfinite(w)] = 0.0
    w = np.maximum(w, 0.0)
    return w


def _rescale_side(weights: np.ndarray, mask: np.ndarray, target_total: float) -> np.ndarray:
    if target_total < 0:
        target_total = 0.0
    side_count = int(mask.sum())
    if side_count == 0:
        return weights

    side_total = float(weights[mask].sum())
    if side_total > EPS:
        weights[mask] = weights[mask] * (target_total / side_total)
    else:
        weights[mask] = target_total / side_count
    return weights


def _lock_intra_side_ratios(w: np.ndarray, mask: np.ndarray, base: np.ndarray) -> np.ndarray:
    """将 mask 标记的子策略权重按 base 的比例重新分配，保持该侧总量不变"""
    side_total = float(w[mask].sum())
    base_side = base[mask]
    base_sum = float(base_side.sum())
    if side_total > EPS and base_sum > EPS:
        w[mask] = side_total * (base_side / base_sum)
    return w


def _apply_exposure_by_leverage(
    weights: np.ndarray,
    direction_signs: np.ndarray,
    exposure_by_lev_threshold: float,
    exposure_by_lev_min: float,
    exposure_by_lev_max: float,
) -> np.ndarray:
    """杠杆率偏低时的二次敞口约束，只通过加仓修正（不减仓）"""
    long_mask = direction_signs > 0
    short_mask = direction_signs < 0
    if (not long_mask.any()) or (not short_mask.any()):
        return weights

    long_total = float(weights[long_mask].sum())
    short_total = float(weights[short_mask].sum())
    total = long_total + short_total
    if total <= EPS:
        return weights

    if total >= exposure_by_lev_threshold:
        return weights

    exposure = long_total - short_total

    if exposure > exposure_by_lev_max:
        target_short = long_total - exposure_by_lev_max
        if target_short > short_total + EPS:
            weights = _rescale_side(weights, short_mask, target_short)

    elif exposure < exposure_by_lev_min:
        target_long = short_total + exposure_by_lev_min
        if target_long > long_total + EPS:
            weights = _rescale_side(weights, long_mask, target_long)

    return weights


def _apply_exposure_limit(
    weights: np.ndarray,
    direction_signs: np.ndarray,
    exposure_limit_min: float,
    exposure_limit_max: float,
) -> np.ndarray:
    long_mask = direction_signs > 0
    short_mask = direction_signs < 0
    if (not long_mask.any()) or (not short_mask.any()):
        return weights

    long_total = float(weights[long_mask].sum())
    short_total = float(weights[short_mask].sum())
    total = long_total + short_total
    if total <= EPS:
        return weights

    exposure = long_total - short_total

    if exposure > exposure_limit_max:
        if total > 1.0:
            if short_total > EPS:
                target_long = short_total + exposure_limit_max
                if target_long < long_total - EPS:
                    weights = _rescale_side(weights, long_mask, target_long)
        else:
            target_short = long_total - exposure_limit_max
            if target_short > short_total + EPS:
                weights = _rescale_side(weights, short_mask, target_short)

    elif exposure < exposure_limit_min:
        if total > 1.0:
            if long_total > EPS:
                target_short = long_total - exposure_limit_min
                if target_short < short_total - EPS:
                    weights = _rescale_side(weights, short_mask, target_short)
        else:
            target_long = short_total + exposure_limit_min
            if target_long > long_total + EPS:
                weights = _rescale_side(weights, long_mask, target_long)

    return weights


def _apply_leverage_limit(
    weights: np.ndarray,
    leverage_limit_min: float,
    leverage_limit_max: float,
    allow_increase: bool,
) -> np.ndarray:
    total = float(weights.sum())
    if total <= EPS:
        return weights

    if (leverage_limit_max is not None) and (total > leverage_limit_max + EPS):
        weights = weights * (leverage_limit_max / total)
        total = float(weights.sum())

    if (
        allow_increase
        and (leverage_limit_min is not None)
        and (total > EPS)
        and (total < leverage_limit_min - EPS)
    ):
        weights = weights * (leverage_limit_min / total)

    return weights


def _compute_short_freeze_flags(
    equity_mat: np.ndarray,
    short_mask: np.ndarray,
    base: np.ndarray,
    begin_times: pd.Series,
    freeze_window_hours: int,
    freeze_threshold: float,
    freeze_duration_hours: int,
) -> np.ndarray:

    n_rows = equity_mat.shape[0]
    trigger_flags = np.zeros(n_rows, dtype=bool)
    freeze_flags = np.zeros(n_rows, dtype=bool)

    if not short_mask.any():
        return freeze_flags

    short_base = base[short_mask]
    short_base_sum = float(short_base.sum())
    if short_base_sum <= EPS:
        return freeze_flags

    short_base_norm = short_base / short_base_sum
    short_equity = (equity_mat[:, short_mask] * short_base_norm[np.newaxis, :]).sum(axis=1)

    # 将时间转为纳秒整数，便于 searchsorted 高效查找
    times_ns = begin_times.values.astype('datetime64[ns]').view(np.int64)
    window_ns = int(pd.Timedelta(hours=freeze_window_hours).total_seconds() * 1e9)

    for i in range(1, n_rows):
        start_ns = times_ns[i] - window_ns
        j = int(np.searchsorted(times_ns, start_ns, side='left'))
        if j >= i:
            continue

        ref_equity = short_equity[j]
        if not np.isfinite(ref_equity) or ref_equity <= EPS:
            continue

        curr_equity = short_equity[i]
        if not np.isfinite(curr_equity):
            continue

        change_rate = curr_equity / ref_equity - 1.0
        if abs(change_rate) > freeze_threshold:
            trigger_flags[i] = True

    # 将每个触发点向后传播 freeze_duration_hours 个周期
    trigger_indices = np.where(trigger_flags)[0]
    for idx in trigger_indices:
        end = min(idx + freeze_duration_hours, n_rows)
        freeze_flags[idx:end] = True

    return freeze_flags


def calc_ratio(equity_dfs: [pd.DataFrame], stg_conf: PosStrategyConfig) -> pd.DataFrame:
    """
    冻结动作：
    - 一旦触发，不仅空头，连多头也一起冻结
    - 最终整个组合恢复为 Step 1 漂移后的自然权重
    """
    _check_mixed_long_short_strategy(stg_conf)

    cap_ratios = stg_conf.params.get('cap_ratios', None)
    direction_list = stg_conf.params.get('direction_list', None)

    init_time_raw = stg_conf.params.get('init_time', None)
    init_time = pd.to_datetime(init_time_raw) if init_time_raw is not None else None

    exposure_limit_enabled = _parse_bool(stg_conf.params.get('exposure_limit_enabled', True), 'exposure_limit_enabled', True)
    exposure_limit_min = _parse_exposure_bound(stg_conf.params.get('exposure_limit_min', 0.0), 'exposure_limit_min', 0.0)
    exposure_limit_max = _parse_exposure_bound(stg_conf.params.get('exposure_limit_max', 0.0), 'exposure_limit_max', 0.0)

    exposure_by_lev_enabled = _parse_bool(stg_conf.params.get('exposure_by_lev_enabled', False), 'exposure_by_lev_enabled', False)
    exposure_by_lev_threshold = _parse_optional_positive_float(
        stg_conf.params.get('exposure_by_lev_threshold', 1.0),
        'exposure_by_lev_threshold',
    )
    exposure_by_lev_min = _parse_exposure_bound(stg_conf.params.get('exposure_by_lev_min', -0.0), 'exposure_by_lev_min', -0.0)
    exposure_by_lev_max = _parse_exposure_bound(stg_conf.params.get('exposure_by_lev_max', 0.0), 'exposure_by_lev_max', 0.0)

    leverage_limit_enabled = _parse_bool(stg_conf.params.get('leverage_limit_enabled', True), 'leverage_limit_enabled', True)
    leverage_limit_min = _parse_optional_positive_float(stg_conf.params.get('leverage_limit_min', 1.0), 'leverage_limit_min')
    leverage_limit_max = _parse_optional_positive_float(stg_conf.params.get('leverage_limit_max', 1.0), 'leverage_limit_max')

    short_freeze_enabled = _parse_bool(
        stg_conf.params.get('short_freeze_enabled', True), 'short_freeze_enabled', True
    )
    short_freeze_window_hours = int(stg_conf.params.get('short_freeze_window_hours', 8))
    short_freeze_threshold = float(stg_conf.params.get('short_freeze_threshold', 0.5))
    short_freeze_duration_hours = int(stg_conf.params.get('short_freeze_duration_hours', 1))

    if short_freeze_duration_hours < 1:
        raise ValueError('`short_freeze_duration_hours` 必须 >= 1')

    if cap_ratios is None or len(cap_ratios) != len(equity_dfs):
        raise ValueError('`cap_ratios` 数量必须与资金曲线数量一致')

    base = np.asarray(cap_ratios, dtype=float)
    if (not np.isfinite(base).all()) or (base < 0).any() or (base.sum() <= EPS):
        raise ValueError('`cap_ratios` 必须是非负数，且总和大于 0')

    if direction_list is None:
        direction_list = ['long'] * len(equity_dfs)
    if len(direction_list) != len(equity_dfs):
        raise ValueError('`direction_list` 长度必须与策略数量一致')
    direction_list = [str(x).lower() for x in direction_list]
    for x in direction_list:
        if x not in {'long', 'short'}:
            raise ValueError('`direction_list` 仅支持 `long` 和 `short`')
    direction_signs = np.asarray([1 if x == 'long' else -1 for x in direction_list], dtype=float)

    long_mask = direction_signs > 0
    short_mask = direction_signs < 0

    if exposure_limit_enabled and (not (-1 <= exposure_limit_min <= exposure_limit_max <= 1)):
        raise ValueError('启用敞口约束时，需满足 -1 <= exposure_limit_min <= exposure_limit_max <= 1')

    if leverage_limit_enabled:
        if leverage_limit_min is None and leverage_limit_max is None:
            raise ValueError('启用杠杆约束时，`leverage_limit_min` 或 `leverage_limit_max` 至少设置一个')
        if (leverage_limit_min is not None) and (leverage_limit_max is not None) and (leverage_limit_min > leverage_limit_max):
            raise ValueError('`leverage_limit_min` 不能大于 `leverage_limit_max`')

    begin_times = pd.to_datetime(equity_dfs[0]['candle_begin_time'])

    if 'pos_close' in equity_dfs[0].columns:
        pos_mat = np.vstack([df['pos_close'].to_numpy(dtype=float) for df in equity_dfs]).T
        has_pos = True
    else:
        pos_mat = np.vstack([df['close'].to_numpy(dtype=float) for df in equity_dfs]).T
        has_pos = False
    equity_mat = np.vstack([df['close'].to_numpy(dtype=float) for df in equity_dfs]).T

    if init_time is not None:
        if begin_times.dt.tz is not None:
            init_time = init_time.tz_localize('UTC')
        if init_time < begin_times.iloc[0]:
            raise ValueError(
                f'`init_time`({init_time}) 早于数据最早时间({begin_times.iloc[0]})，'
                f'数据不足以从指定时间开始初始化'
            )
        init_indices = np.where(begin_times >= init_time)[0]
        if len(init_indices) == 0:
            raise ValueError(f'`init_time`({init_time}) 晚于所有数据时间，无法初始化')
        init_index = int(init_indices[0])
    else:
        init_index = 0

    # 预计算冻结标记（外层已确保无空头时全为 False，主循环无需再检查 short_mask）
    if short_freeze_enabled and short_mask.any():
        short_freeze_flags = _compute_short_freeze_flags(
            equity_mat=equity_mat,
            short_mask=short_mask,
            base=base,
            begin_times=begin_times,
            freeze_window_hours=short_freeze_window_hours,
            freeze_threshold=short_freeze_threshold,
            freeze_duration_hours=short_freeze_duration_hours,
        )
        freeze_count = int(short_freeze_flags.sum())
        if freeze_count > 0:
            print(
                f'[多空冻结保护] 共 {freeze_count} 个时间点触发冻结'
                f'（触发窗口={short_freeze_window_hours}h, 阈值={short_freeze_threshold:.0%}, '
                f'持续={short_freeze_duration_hours}h）'
            )
    else:
        short_freeze_flags = np.zeros(len(begin_times), dtype=bool)

    weights = np.zeros_like(pos_mat, dtype=float)
    w_prev = np.zeros_like(base, dtype=float)

    for i in range(len(begin_times)):
        if i < init_index:
            weights[i] = 0.0
            continue

        if i == init_index:
            w = _sanitize_weights(base)
        else:
            prev_equity = equity_mat[i - 1]
            curr_equity = equity_mat[i]
            eq_factor = np.ones_like(base, dtype=float)
            valid_eq = np.isfinite(prev_equity) & (prev_equity > 0) & np.isfinite(curr_equity)
            eq_factor[valid_eq] = curr_equity[valid_eq] / prev_equity[valid_eq]

            pos_factor = np.ones_like(base, dtype=float)
            for idx, direction in enumerate(direction_list):
                if direction == 'short':
                    pos_factor[idx] = max(0.0, 2.0 - eq_factor[idx])
                else:
                    if has_pos:
                        prev_pos = pos_mat[i - 1, idx]
                        curr_pos = pos_mat[i, idx]
                        if np.isfinite(prev_pos) and prev_pos > 0 and np.isfinite(curr_pos):
                            pos_factor[idx] = curr_pos / prev_pos
                        else:
                            pos_factor[idx] = eq_factor[idx]
                    else:
                        pos_factor[idx] = eq_factor[idx]

            numer = w_prev * pos_factor
            denom = 1.0 + (w_prev * (eq_factor - 1.0)).sum()
            if (denom > EPS) and np.isfinite(denom):
                w = numer / denom
            else:
                w = w_prev.copy()

        w = _sanitize_weights(w)

        if short_freeze_flags[i]:
            # 冻结：跳过所有约束，直接使用漂移后的自然权重
            print(f'[冻结触发] {begin_times.iloc[i]}  权重保持漂移值: {np.round(w, 4)}')
        else:
            # Step 2: 同侧内部锁比例
            if long_mask.any():
                w = _lock_intra_side_ratios(w, long_mask, base)
            if short_mask.any():
                w = _lock_intra_side_ratios(w, short_mask, base)
            w = _sanitize_weights(w)

            # Step 3: 敞口约束
            if exposure_limit_enabled:
                w = _apply_exposure_limit(
                    w,
                    direction_signs=direction_signs,
                    exposure_limit_min=exposure_limit_min,
                    exposure_limit_max=exposure_limit_max,
                )
                w = _sanitize_weights(w)

            # Step 3b: 基于杠杆率的二次敞口约束
            if exposure_by_lev_enabled:
                w = _apply_exposure_by_leverage(
                    w,
                    direction_signs=direction_signs,
                    exposure_by_lev_threshold=exposure_by_lev_threshold,
                    exposure_by_lev_min=exposure_by_lev_min,
                    exposure_by_lev_max=exposure_by_lev_max,
                )
                w = _sanitize_weights(w)

            # Step 4: 杠杆上下限约束
            if leverage_limit_enabled:
                is_first = (i == init_index)
                w = _apply_leverage_limit(
                    w,
                    leverage_limit_min=leverage_limit_min,
                    leverage_limit_max=leverage_limit_max,
                    allow_increase=not is_first,
                )
                w = _sanitize_weights(w)

        weights[i] = w
        w_prev = w.copy()

    return pd.DataFrame(weights, columns=range(weights.shape[1]), index=begin_times)
