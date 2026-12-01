"""Core tyre degradation analysis pipeline for Qatar Grand Prix Race sessions."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import linregress


COMPOUND_ORDER = [
    "SOFT",
    "MEDIUM",
    "HARD",
    "INTERMEDIATE",
    "WET",
    "STINT 1",
    "STINT 2",
    "STINT 3",
    "STINT 4",
    "STINT 5",
    "STINT 6",
]
COMPOUND_COLORS = {
    "SOFT": "#EF4444",
    "MEDIUM": "#F59E0B",
    "HARD": "#E5E7EB",
    "INTERMEDIATE": "#10B981",
    "WET": "#3B82F6",
    "STINT 1": "#38BDF8",
    "STINT 2": "#F59E0B",
    "STINT 3": "#10B981",
    "STINT 4": "#A855F7",
    "STINT 5": "#EC4899",
    "STINT 6": "#F97316",
    "UNKNOWN": "#9CA3AF",
}


@dataclass
class AnalysisConfig:
    """Configuration options controlling lap filtering and degradation math."""

    fuel_correction: bool = True
    fuel_effect_per_lap: float = 0.038
    min_stint_laps: int = 4
    outlier_iqr_multiplier: float = 2.0
    min_outlier_margin_sec: float = 1.5
    sc_lap_margin_sec: float = 6.0


def _safe_float(value: Any, decimals: int = 4) -> float | None:
    if value is None or (isinstance(value, float) and (np.isnan(value) or np.isinf(value))):
        return None
    return round(float(value), decimals)


def _get_label_color(label: str) -> str:
    return COMPOUND_COLORS.get(label, COMPOUND_COLORS["UNKNOWN"])


def _fit_linear_regression(x: np.ndarray, y: np.ndarray) -> tuple[float, float, float]:
    """Return (slope, intercept, r_squared) for y ~ slope * x + intercept."""
    if len(x) < 2 or np.allclose(x, x[0]):
        return 0.0, float(np.mean(y)), 0.0

    result = linregress(x, y)
    slope = float(result.slope)
    intercept = float(result.intercept)
    r_squared = float(result.rvalue ** 2) if not np.isnan(result.rvalue) else 0.0
    r_squared = max(0.0, min(1.0, r_squared))
    return slope, intercept, r_squared


def _prepare_laps_dataframe(laps_df: pd.DataFrame) -> pd.DataFrame:
    """Normalize columns and compute raw lap seconds from an Ergast/FastF1 DataFrame."""
    df = laps_df.copy()

    if "LapTimeSeconds" not in df.columns:
        if pd.api.types.is_timedelta64_dtype(df["LapTime"]):
            df["LapTimeSeconds"] = df["LapTime"].dt.total_seconds()
        else:
            df["LapTimeSeconds"] = pd.to_numeric(df["LapTime"], errors="coerce")

    df["LapNumber"] = pd.to_numeric(df["LapNumber"], errors="coerce")
    df["Stint"] = pd.to_numeric(df["Stint"], errors="coerce")
    df["TyreLife"] = pd.to_numeric(df["TyreLife"], errors="coerce")

    if "Compound" in df.columns:
        df["Compound"] = df["Compound"].fillna("UNKNOWN").astype(str).str.upper()
    else:
        df["Compound"] = "UNKNOWN"

    # When compound names aren't supplied (Ergast), label by reconstructed Stint number.
    unknown_mask = (df["Compound"] == "UNKNOWN") & df["Stint"].notna()
    if unknown_mask.any():
        df.loc[unknown_mask, "Compound"] = df.loc[unknown_mask, "Stint"].astype(int).map(
            lambda s: f"STINT {s}"
        )

    df["Driver"] = df["Driver"].astype(str)
    df["Team"] = df.get("Team", pd.Series("Unknown Team", index=df.index)).fillna("Unknown Team").astype(str)

    if "FreshTyre" in df.columns:
        df["FreshTyre"] = df["FreshTyre"].fillna(True).astype(bool)
    else:
        df["FreshTyre"] = True

    if "TrackStatus" in df.columns:
        df["TrackStatus"] = df["TrackStatus"].fillna("1").astype(str).str.strip()
    else:
        df["TrackStatus"] = "1"

    if "IsAccurate" in df.columns:
        df["IsAccurate"] = df["IsAccurate"].fillna(True).astype(bool)
    else:
        df["IsAccurate"] = True

    return df


def _filter_clean_laps(df: pd.DataFrame, config: AnalysisConfig) -> tuple[pd.DataFrame, dict[str, int]]:
    """Apply F1 race hygiene rules, SC/VSC field-slow detection, and per-stint IQR outlier removal."""
    total_recorded = int(len(df))

    valid_time_mask = df["LapTimeSeconds"].notna() & (df["LapTimeSeconds"] > 0)
    lap1_mask = df["LapNumber"] > 1

    pit_in_na = df["PitInTime"].isna() if "PitInTime" in df.columns else pd.Series(True, index=df.index)
    pit_out_na = df["PitOutTime"].isna() if "PitOutTime" in df.columns else pd.Series(True, index=df.index)
    if "IsPitLap" in df.columns:
        non_pit_mask = ~df["IsPitLap"].fillna(False).astype(bool) & pit_in_na & pit_out_na
    else:
        non_pit_mask = pit_in_na & pit_out_na

    green_flag_mask = df["TrackStatus"] == "1"
    accurate_mask = df["IsAccurate"]
    valid_stint_mask = df["Stint"].notna() & df["TyreLife"].notna() & (df["Compound"] != "UNKNOWN")

    base_mask = (
        valid_time_mask
        & lap1_mask
        & non_pit_mask
        & green_flag_mask
        & accurate_mask
        & valid_stint_mask
    )
    pre_sc_df = df.loc[base_mask].copy()

    # Detect race-wide neutralized laps (Safety Car / VSC) via field-median lap time spikes.
    sc_removed = 0
    if not pre_sc_df.empty:
        race_median = float(pre_sc_df["LapTimeSeconds"].median())
        lap_medians = pre_sc_df.groupby("LapNumber")["LapTimeSeconds"].median()
        slow_threshold = race_median + config.sc_lap_margin_sec
        slow_lap_numbers = set(lap_medians[lap_medians > slow_threshold].index.tolist())
        if slow_lap_numbers:
            is_slow_lap = pre_sc_df["LapNumber"].isin(slow_lap_numbers)
            sc_removed = int(is_slow_lap.sum())
            pre_outlier_df = pre_sc_df.loc[~is_slow_lap].copy()
        else:
            pre_outlier_df = pre_sc_df
    else:
        pre_outlier_df = pre_sc_df

    # Per-stint IQR / median outlier removal to drop traffic, battles, or lockups.
    keep_indices: list[Any] = []
    outlier_removed = 0
    for _, stint_group in pre_outlier_df.groupby(["Driver", "Stint"], sort=False):
        times = stint_group["LapTimeSeconds"]
        if len(times) < 4:
            keep_indices.extend(stint_group.index.tolist())
            continue

        median = float(times.median())
        q1 = float(times.quantile(0.25))
        q3 = float(times.quantile(0.75))
        iqr = max(0.0, q3 - q1)
        margin = max(config.min_outlier_margin_sec, config.outlier_iqr_multiplier * iqr)
        inliers = stint_group[(times >= median - margin) & (times <= median + margin)]
        outlier_removed += int(len(stint_group) - len(inliers))
        keep_indices.extend(inliers.index.tolist())

    clean_df = pre_outlier_df.loc[keep_indices].sort_values(["Team", "Driver", "LapNumber"]).copy()

    filter_stats = {
        "total_recorded_laps": total_recorded,
        "excluded_non_green_or_pit_or_lap1": int(total_recorded - len(pre_sc_df)),
        "excluded_sc_or_slow_laps": sc_removed,
        "excluded_outliers": outlier_removed,
        "clean_laps_used": int(len(clean_df)),
    }
    return clean_df, filter_stats


def _build_all_stints_timeline(
    raw_df: pd.DataFrame,
    stint_metrics_map: dict[tuple[str, int], dict[str, Any]],
    team_colors: dict[str, str],
    driver_meta: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build full race strategy timeline for every driver across all teams."""
    valid_stints = raw_df[raw_df["Stint"].notna() & raw_df["LapNumber"].notna()].copy()
    driver_timelines: list[dict[str, Any]] = []

    for (team, driver), drv_df in valid_stints.groupby(["Team", "Driver"], sort=False):
        stints_list: list[dict[str, Any]] = []
        for stint_num, grp in drv_df.groupby("Stint", sort=True):
            stint_int = int(stint_num)
            start_lap = int(grp["LapNumber"].min())
            end_lap = int(grp["LapNumber"].max())
            compound = str(grp["Compound"].mode().iloc[0]) if not grp["Compound"].mode().empty else f"STINT {stint_int}"
            fresh_tyre = bool(grp["FreshTyre"].iloc[0]) if "FreshTyre" in grp.columns else True
            analyzed = stint_metrics_map.get((driver, stint_int))
            stints_list.append(
                {
                    "stint": stint_int,
                    "compound": compound,
                    "compound_color": _get_label_color(compound),
                    "start_lap": start_lap,
                    "end_lap": end_lap,
                    "total_laps": int(end_lap - start_lap + 1),
                    "fresh_tyre": fresh_tyre,
                    "qualified_for_deg": analyzed is not None,
                    "deg_slope_sec_per_lap": analyzed["deg_slope_sec_per_lap"] if analyzed else None,
                    "avg_pace_sec": analyzed["avg_pace_sec"] if analyzed else None,
                }
            )

        meta = driver_meta.get(driver, {})
        driver_timelines.append(
            {
                "driver": driver,
                "full_name": meta.get("full_name", driver),
                "team": team,
                "team_color": team_colors.get(team, "#888888"),
                "finish_position": meta.get("finish_position"),
                "total_race_laps": int(drv_df["LapNumber"].max()),
                "stints": stints_list,
            }
        )

    driver_timelines.sort(
        key=lambda d: (
            d["finish_position"] if d["finish_position"] is not None else 999,
            d["team"],
            d["driver"],
        )
    )
    return driver_timelines


def _aggregate_compound_stats(stints: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Aggregate degradation metrics grouped by stint/compound label."""
    by_compound: dict[str, dict[str, Any]] = {}
    grouped: dict[str, list[dict[str, Any]]] = {}
    for s in stints:
        grouped.setdefault(s["compound"], []).append(s)

    ordered_compounds = [c for c in COMPOUND_ORDER if c in grouped] + [
        c for c in sorted(grouped) if c not in COMPOUND_ORDER
    ]
    for compound in ordered_compounds:
        items = grouped[compound]
        weights = np.array([item["clean_laps_count"] for item in items], dtype=float)
        slopes = np.array([item["deg_slope_sec_per_lap"] for item in items], dtype=float)
        paces = np.array([item["avg_pace_sec"] for item in items], dtype=float)
        bases = np.array([item["base_pace_sec"] for item in items], dtype=float)
        lengths = np.array([item["total_stint_laps"] for item in items], dtype=float)

        total_weight = float(np.sum(weights))
        avg_deg = float(np.sum(slopes * weights) / total_weight) if total_weight > 0 else float(np.mean(slopes))
        avg_pace = float(np.sum(paces * weights) / total_weight) if total_weight > 0 else float(np.mean(paces))
        avg_base = float(np.sum(bases * weights) / total_weight) if total_weight > 0 else float(np.mean(bases))

        by_compound[compound] = {
            "compound": compound,
            "color": _get_label_color(compound),
            "avg_deg_sec_per_lap": _safe_float(avg_deg, 4),
            "avg_pace_sec": _safe_float(avg_pace, 3),
            "avg_base_pace_sec": _safe_float(avg_base, 3),
            "avg_stint_length": _safe_float(float(np.mean(lengths)), 1),
            "max_stint_length": int(np.max(lengths)),
            "stint_count": len(items),
            "clean_laps_count": int(total_weight),
        }
    return by_compound


def _build_team_and_teammate_summaries(
    qualified_stints: list[dict[str, Any]],
    all_teams: list[str],
    team_colors: dict[str, str],
    driver_meta: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Compute all-team leaderboard and internal driver-vs-teammate comparisons."""
    team_summaries: list[dict[str, Any]] = []
    teammate_comparisons: list[dict[str, Any]] = []

    stints_by_team: dict[str, list[dict[str, Any]]] = {team: [] for team in all_teams}
    for s in qualified_stints:
        stints_by_team.setdefault(s["team"], []).append(s)

    for team, team_stints in stints_by_team.items():
        color = team_colors.get(team, "#888888")
        if not team_stints:
            team_summaries.append(
                {
                    "rank": None,
                    "team": team,
                    "team_color": color,
                    "avg_deg_sec_per_lap": None,
                    "avg_pace_sec": None,
                    "avg_base_pace_sec": None,
                    "pace_delta_to_fastest_sec": None,
                    "qualified_stint_count": 0,
                    "clean_laps_count": 0,
                    "compounds": {},
                    "drivers": [],
                }
            )
            continue

        weights = np.array([s["clean_laps_count"] for s in team_stints], dtype=float)
        slopes = np.array([s["deg_slope_sec_per_lap"] for s in team_stints], dtype=float)
        paces = np.array([s["avg_pace_sec"] for s in team_stints], dtype=float)
        bases = np.array([s["base_pace_sec"] for s in team_stints], dtype=float)
        total_w = float(np.sum(weights))

        team_avg_deg = float(np.sum(slopes * weights) / total_w)
        team_avg_pace = float(np.sum(paces * weights) / total_w)
        team_avg_base = float(np.sum(bases * weights) / total_w)
        compound_stats = _aggregate_compound_stats(team_stints)

        stints_by_driver: dict[str, list[dict[str, Any]]] = {}
        for s in team_stints:
            stints_by_driver.setdefault(s["driver"], []).append(s)

        driver_cards: list[dict[str, Any]] = []
        for drv, drv_stints in stints_by_driver.items():
            dw = np.array([s["clean_laps_count"] for s in drv_stints], dtype=float)
            ds = np.array([s["deg_slope_sec_per_lap"] for s in drv_stints], dtype=float)
            dp = np.array([s["avg_pace_sec"] for s in drv_stints], dtype=float)
            db = np.array([s["base_pace_sec"] for s in drv_stints], dtype=float)
            d_total_w = float(np.sum(dw))
            meta = driver_meta.get(drv, {})
            driver_cards.append(
                {
                    "driver": drv,
                    "full_name": meta.get("full_name", drv),
                    "finish_position": meta.get("finish_position"),
                    "avg_deg_sec_per_lap": _safe_float(float(np.sum(ds * dw) / d_total_w), 4),
                    "avg_pace_sec": _safe_float(float(np.sum(dp * dw) / d_total_w), 3),
                    "avg_base_pace_sec": _safe_float(float(np.sum(db * dw) / d_total_w), 3),
                    "qualified_stint_count": len(drv_stints),
                    "clean_laps_count": int(d_total_w),
                    "compounds": _aggregate_compound_stats(drv_stints),
                }
            )

        driver_cards.sort(
            key=lambda d: (
                d["avg_deg_sec_per_lap"] if d["avg_deg_sec_per_lap"] is not None else 999.0,
                d["driver"],
            )
        )

        matched_compound_deltas: list[dict[str, Any]] = []
        overall_deg_diff = None
        overall_pace_diff = None
        better_deg_driver = driver_cards[0]["driver"] if driver_cards else None
        faster_pace_driver = None

        if len(driver_cards) >= 2:
            d1, d2 = driver_cards[0], driver_cards[1]
            overall_deg_diff = _safe_float(
                (d1["avg_deg_sec_per_lap"] or 0.0) - (d2["avg_deg_sec_per_lap"] or 0.0), 4
            )
            overall_pace_diff = _safe_float(
                (d1["avg_pace_sec"] or 0.0) - (d2["avg_pace_sec"] or 0.0), 3
            )
            if d1["avg_pace_sec"] is not None and d2["avg_pace_sec"] is not None:
                faster_pace_driver = d1["driver"] if d1["avg_pace_sec"] <= d2["avg_pace_sec"] else d2["driver"]

            all_known = COMPOUND_ORDER + [
                c for c in sorted(set(d1["compounds"]) & set(d2["compounds"])) if c not in COMPOUND_ORDER
            ]
            shared_compounds = [
                c for c in all_known if c in d1["compounds"] and c in d2["compounds"]
            ]
            for comp in shared_compounds:
                c1 = d1["compounds"][comp]
                c2 = d2["compounds"][comp]
                matched_compound_deltas.append(
                    {
                        "compound": comp,
                        "color": _get_label_color(comp),
                        "driver_1": d1["driver"],
                        "driver_1_deg": c1["avg_deg_sec_per_lap"],
                        "driver_1_pace": c1["avg_pace_sec"],
                        "driver_2": d2["driver"],
                        "driver_2_deg": c2["avg_deg_sec_per_lap"],
                        "driver_2_pace": c2["avg_pace_sec"],
                        "deg_delta_d1_minus_d2": _safe_float(
                            c1["avg_deg_sec_per_lap"] - c2["avg_deg_sec_per_lap"], 4
                        ),
                        "pace_delta_d1_minus_d2": _safe_float(
                            c1["avg_pace_sec"] - c2["avg_pace_sec"], 3
                        ),
                    }
                )
        elif len(driver_cards) == 1:
            faster_pace_driver = driver_cards[0]["driver"]

        team_summaries.append(
            {
                "rank": None,
                "team": team,
                "team_color": color,
                "avg_deg_sec_per_lap": _safe_float(team_avg_deg, 4),
                "avg_pace_sec": _safe_float(team_avg_pace, 3),
                "avg_base_pace_sec": _safe_float(team_avg_base, 3),
                "pace_delta_to_fastest_sec": None,
                "qualified_stint_count": len(team_stints),
                "clean_laps_count": int(total_w),
                "compounds": compound_stats,
                "drivers": [d["driver"] for d in driver_cards],
            }
        )

        teammate_comparisons.append(
            {
                "team": team,
                "team_color": color,
                "team_avg_deg_sec_per_lap": _safe_float(team_avg_deg, 4),
                "better_deg_driver": better_deg_driver,
                "faster_pace_driver": faster_pace_driver,
                "deg_gap_sec_per_lap": abs(overall_deg_diff) if overall_deg_diff is not None else None,
                "pace_gap_sec": abs(overall_pace_diff) if overall_pace_diff is not None else None,
                "drivers": driver_cards,
                "matched_compound_deltas": matched_compound_deltas,
            }
        )

    ranked = [t for t in team_summaries if t["avg_deg_sec_per_lap"] is not None]
    unranked = [t for t in team_summaries if t["avg_deg_sec_per_lap"] is None]
    ranked.sort(key=lambda t: t["avg_deg_sec_per_lap"])

    fastest_pace = min((t["avg_pace_sec"] for t in ranked if t["avg_pace_sec"] is not None), default=None)
    for idx, team_row in enumerate(ranked, start=1):
        team_row["rank"] = idx
        if fastest_pace is not None and team_row["avg_pace_sec"] is not None:
            team_row["pace_delta_to_fastest_sec"] = _safe_float(
                team_row["avg_pace_sec"] - fastest_pace, 3
            )

    team_order = {t["team"]: (t["rank"] if t["rank"] is not None else 999) for t in ranked + unranked}
    teammate_comparisons.sort(key=lambda t: (team_order.get(t["team"], 999), t["team"]))

    return ranked + unranked, teammate_comparisons


def analyze_race_degradation(
    laps_df: pd.DataFrame,
    *,
    year: int,
    round_number: int | None = None,
    race_date: str | None = None,
    event_name: str = "Qatar Grand Prix",
    circuit_name: str = "Lusail International Circuit",
    data_source: str = "FastF1 Ergast API",
    has_compound_names: bool = False,
    total_race_laps: int | None = None,
    team_colors: dict[str, str] | None = None,
    driver_meta: dict[str, dict[str, Any]] | None = None,
    config: AnalysisConfig | None = None,
) -> dict[str, Any]:
    """Run end-to-end Qatar GP tyre degradation analysis for all teams and drivers."""
    cfg = config or AnalysisConfig()
    team_colors = team_colors or {}
    driver_meta = driver_meta or {}

    if laps_df.empty:
        raise ValueError("No lap timing records found for this race session.")

    prepared_df = _prepare_laps_dataframe(laps_df)
    race_laps = int(total_race_laps or prepared_df["LapNumber"].max() or 57)

    all_teams = sorted(prepared_df["Team"].dropna().unique().tolist())
    clean_df, filter_stats = _filter_clean_laps(prepared_df, cfg)

    # Normalize to end-of-race fuel load so early and late stints compare fairly.
    if cfg.fuel_correction:
        clean_df["AnalyzedLapSeconds"] = (
            clean_df["LapTimeSeconds"] - (race_laps - clean_df["LapNumber"]) * cfg.fuel_effect_per_lap
        )
    else:
        clean_df["AnalyzedLapSeconds"] = clean_df["LapTimeSeconds"]

    raw_stint_lengths: dict[tuple[str, int], int] = {}
    for (drv, stint_num), grp in prepared_df[prepared_df["Stint"].notna()].groupby(["Driver", "Stint"]):
        raw_stint_lengths[(str(drv), int(stint_num))] = int(
            grp["LapNumber"].max() - grp["LapNumber"].min() + 1
        )

    qualified_stints: list[dict[str, Any]] = []
    stint_metrics_map: dict[tuple[str, int], dict[str, Any]] = {}
    lap_points: list[dict[str, Any]] = []

    for (team, driver, stint_num), grp in clean_df.groupby(["Team", "Driver", "Stint"], sort=False):
        stint_int = int(stint_num)
        clean_count = int(len(grp))
        compound = str(grp["Compound"].mode().iloc[0]) if not grp["Compound"].mode().empty else f"STINT {stint_int}"
        fresh_tyre = bool(grp["FreshTyre"].iloc[0])

        grp_sorted = grp.sort_values("TyreLife")
        x = grp_sorted["TyreLife"].to_numpy(dtype=float)
        y = grp_sorted["AnalyzedLapSeconds"].to_numpy(dtype=float)

        qualified = clean_count >= cfg.min_stint_laps
        slope = None
        intercept = None
        r_squared = None
        cliff_delta = None

        if qualified:
            slope_val, intercept_val, r2_val = _fit_linear_regression(x, y)
            slope = _safe_float(slope_val, 4)
            intercept = _safe_float(intercept_val + slope_val, 3)
            r_squared = _safe_float(r2_val, 3)

            if clean_count >= 6:
                mid = clean_count // 2
                early_slope, _, _ = _fit_linear_regression(x[:mid], y[:mid])
                late_slope, _, _ = _fit_linear_regression(x[mid:], y[mid:])
                cliff_delta = _safe_float(late_slope - early_slope, 4)

            stint_record = {
                "team": team,
                "team_color": team_colors.get(team, "#888888"),
                "driver": driver,
                "full_name": driver_meta.get(driver, {}).get("full_name", driver),
                "stint": stint_int,
                "compound": compound,
                "compound_color": _get_label_color(compound),
                "fresh_tyre": fresh_tyre,
                "start_lap": int(grp_sorted["LapNumber"].min()),
                "end_lap": int(grp_sorted["LapNumber"].max()),
                "total_stint_laps": raw_stint_lengths.get((driver, stint_int), clean_count),
                "clean_laps_count": clean_count,
                "deg_slope_sec_per_lap": slope,
                "base_pace_sec": intercept,
                "avg_pace_sec": _safe_float(float(np.mean(y)), 3),
                "best_lap_sec": _safe_float(float(np.min(y)), 3),
                "r_squared": r_squared,
                "cliff_slope_delta": cliff_delta,
                "trendline": [
                    {"tyre_life": int(x[0]), "predicted_sec": _safe_float(slope_val * x[0] + intercept_val, 3)},
                    {"tyre_life": int(x[-1]), "predicted_sec": _safe_float(slope_val * x[-1] + intercept_val, 3)},
                ],
            }
            qualified_stints.append(stint_record)
            stint_metrics_map[(driver, stint_int)] = stint_record

        for row in grp_sorted.itertuples(index=False):
            lap_points.append(
                {
                    "team": team,
                    "team_color": team_colors.get(team, "#888888"),
                    "driver": driver,
                    "stint": stint_int,
                    "compound": compound,
                    "lap_number": int(row.LapNumber),
                    "tyre_life": int(row.TyreLife),
                    "raw_lap_sec": _safe_float(row.LapTimeSeconds, 3),
                    "analyzed_lap_sec": _safe_float(row.AnalyzedLapSeconds, 3),
                    "qualified_stint": qualified,
                }
            )

    team_leaderboard, teammate_comparisons = _build_team_and_teammate_summaries(
        qualified_stints=qualified_stints,
        all_teams=all_teams,
        team_colors=team_colors,
        driver_meta=driver_meta,
    )
    compound_overview = _aggregate_compound_stats(qualified_stints)
    strategy_timeline = _build_all_stints_timeline(
        raw_df=prepared_df,
        stint_metrics_map=stint_metrics_map,
        team_colors=team_colors,
        driver_meta=driver_meta,
    )

    return {
        "meta": {
            "year": year,
            "round_number": round_number,
            "race_date": race_date,
            "session_type": "R",
            "session_name": "Race",
            "event_name": event_name,
            "circuit": circuit_name,
            "data_source": data_source,
            "has_compound_names": has_compound_names,
            "total_race_laps": race_laps,
            "teams_count": len(all_teams),
            "drivers_count": len(strategy_timeline),
            "qualified_stints_count": len(qualified_stints),
            "fuel_correction": cfg.fuel_correction,
            "fuel_effect_per_lap": cfg.fuel_effect_per_lap,
            "min_stint_laps": cfg.min_stint_laps,
            "filter_stats": filter_stats,
        },
        "team_leaderboard": team_leaderboard,
        "teammate_comparisons": teammate_comparisons,
        "compound_overview": compound_overview,
        "stints": qualified_stints,
        "lap_points": lap_points,
        "strategy_timeline": strategy_timeline,
    }


def export_analysis_to_csv(analysis: dict[str, Any]) -> str:
    """Serialize stint-level and team-level degradation metrics into CSV format."""
    output = io.StringIO()
    writer = csv.writer(output)
    meta = analysis["meta"]

    writer.writerow(
        [
            "Year",
            "Round",
            "Session",
            "Team",
            "TeamRank",
            "Driver",
            "FullName",
            "Stint",
            "StintOrCompound",
            "StartLap",
            "EndLap",
            "TotalStintLaps",
            "CleanLapsUsed",
            "FuelCorrectionEnabled",
            "FuelEffectSecPerLap",
            "DegSlopeSecPerLap",
            "BasePaceSec",
            "AvgPaceSec",
            "BestLapSec",
            "RSquared",
            "CliffSlopeDelta",
        ]
    )

    rank_lookup = {row["team"]: row["rank"] for row in analysis.get("team_leaderboard", [])}
    for stint in analysis.get("stints", []):
        writer.writerow(
            [
                meta["year"],
                meta.get("round_number") or "",
                meta["session_name"],
                stint["team"],
                rank_lookup.get(stint["team"], ""),
                stint["driver"],
                stint["full_name"],
                stint["stint"],
                stint["compound"],
                stint["start_lap"],
                stint["end_lap"],
                stint["total_stint_laps"],
                stint["clean_laps_count"],
                meta["fuel_correction"],
                meta["fuel_effect_per_lap"],
                stint["deg_slope_sec_per_lap"],
                stint["base_pace_sec"],
                stint["avg_pace_sec"],
                stint["best_lap_sec"],
                stint["r_squared"],
                stint["cliff_slope_delta"] if stint["cliff_slope_delta"] is not None else "",
            ]
        )

    return output.getvalue()
