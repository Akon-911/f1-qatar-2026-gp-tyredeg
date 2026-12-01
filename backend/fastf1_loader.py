"""FastF1 Ergast loader, stint reconstructor, and caching layer for Qatar GP races."""

from __future__ import annotations

import os
import time
from pathlib import Path
from threading import Lock
from typing import Any, Callable

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = PROJECT_ROOT / "cache" / "fastf1"
MPL_CACHE_DIR = PROJECT_ROOT / "cache" / "matplotlib"

CACHE_DIR.mkdir(parents=True, exist_ok=True)
MPL_CACHE_DIR.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("MPLCONFIGDIR", str(MPL_CACHE_DIR))

import fastf1  # noqa: E402
from fastf1.ergast import Ergast  # noqa: E402
from fastf1.exceptions import ErgastInvalidRequestError  # noqa: E402

from backend.deg_analyzer import AnalysisConfig, analyze_race_degradation  # noqa: E402

fastf1.Cache.configure(cache_dir=str(CACHE_DIR))

# Lusail hosted Qatar GP in 2021, 2023, 2024, 2025, 2026 (no race in 2022).
QATAR_GP_SEASONS = [
    {"year": 2026, "label": "2026 Qatar GP (Race)", "note": "Round 22 · Lusail"},
    {"year": 2025, "label": "2025 Qatar GP (Race)", "note": "Round 23 · Lusail"},
    {"year": 2024, "label": "2024 Qatar GP (Race)", "note": "Round 23 · Lusail"},
    {"year": 2023, "label": "2023 Qatar GP (Race)", "note": "Round 17 · Lusail"},
    {"year": 2021, "label": "2021 Qatar GP (Race)", "note": "Round 20 · Inaugural GP"},
]

SUPPORTED_YEARS = {item["year"] for item in QATAR_GP_SEASONS}

CONSTRUCTOR_COLORS = {
    "Red Bull": "#3671C6",
    "Ferrari": "#E8002D",
    "McLaren": "#FF8000",
    "Mercedes": "#27F4D2",
    "Aston Martin": "#229971",
    "Alpine F1 Team": "#FF87BC",
    "Alpine": "#FF87BC",
    "Williams": "#64C4FF",
    "RB F1 Team": "#6692FF",
    "Racing Bulls": "#6692FF",
    "AlphaTauri": "#5E8FAA",
    "Haas F1 Team": "#B6BABD",
    "Sauber": "#52E252",
    "Kick Sauber": "#52E252",
    "Alfa Romeo": "#C92D4B",
    "Audi": "#D5001C",
    "Cadillac F1 Team": "#D4AF37",
}

FALLBACK_PALETTE = [
    "#3671C6",
    "#E8002D",
    "#FF8000",
    "#27F4D2",
    "#229971",
    "#FF87BC",
    "#64C4FF",
    "#6692FF",
    "#B6BABD",
    "#52E252",
    "#D4AF37",
]

_SESSION_CACHE: dict[int, dict[str, Any]] = {}
_CACHE_LOCK = Lock()


def _to_df(resp: Any) -> pd.DataFrame:
    if isinstance(resp, pd.DataFrame):
        return resp
    if hasattr(resp, "content") and len(resp.content) > 0:
        return resp.content[0]
    return pd.DataFrame()


def _call_with_backoff(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Retry Ergast calls politely if Jolpica returns HTTP 429 Too Many Requests."""
    delay = 1.0
    for attempt in range(4):
        try:
            return fn(*args, **kwargs)
        except ErgastInvalidRequestError as exc:
            if "Too Many Requests" in str(exc) and attempt < 3:
                time.sleep(delay)
                delay *= 2.0
                continue
            raise


def _fetch_all_pages(fetch_fn: Callable[..., Any], **kwargs: Any) -> pd.DataFrame:
    """Fetch all paginated pages from an Ergast endpoint with rate-limit backoff."""
    resp = _call_with_backoff(fetch_fn, **kwargs)
    first_df = _to_df(resp)
    if first_df.empty:
        return first_df

    pages = [first_df]
    while hasattr(resp, "get_next_result_page"):
        try:
            time.sleep(0.25)
            resp = _call_with_backoff(resp.get_next_result_page)
        except ValueError:
            break
        next_df = _to_df(resp)
        if next_df.empty:
            break
        pages.append(next_df)

    return pd.concat(pages, ignore_index=True)


def get_available_seasons() -> list[dict[str, Any]]:
    """Return supported Qatar GP Race seasons and cache status."""
    http_cache_exists = (CACHE_DIR / "fastf1_http_cache.sqlite").exists()
    return [
        {
            **item,
            "session": "R",
            "cached_locally": item["year"] in _SESSION_CACHE or http_cache_exists,
        }
        for item in QATAR_GP_SEASONS
    ]


def _resolve_team_colors(teams: list[str]) -> dict[str, str]:
    colors: dict[str, str] = {}
    for idx, team in enumerate(teams):
        colors[team] = CONSTRUCTOR_COLORS.get(team, FALLBACK_PALETTE[idx % len(FALLBACK_PALETTE)])
    return colors


def _reconstruct_laps_from_ergast(
    laps_df: pd.DataFrame,
    pits_df: pd.DataFrame,
    results_df: pd.DataFrame,
) -> tuple[pd.DataFrame, dict[str, dict[str, Any]]]:
    """Combine Ergast lap times, pit stops, and race results into stint-tagged laps."""
    driver_to_team: dict[str, str] = {}
    driver_to_code: dict[str, str] = {}
    driver_meta: dict[str, dict[str, Any]] = {}

    if not results_df.empty:
        for row in results_df.itertuples(index=False):
            drv_id = str(getattr(row, "driverId", ""))
            if not drv_id:
                continue
            code = getattr(row, "driverCode", None)
            abbr = str(code).strip().upper() if code and pd.notna(code) else drv_id[:3].upper()
            team = str(getattr(row, "constructorName", "Unknown Team") or "Unknown Team")
            given = str(getattr(row, "givenName", "") or "")
            family = str(getattr(row, "familyName", "") or "")
            full_name = f"{given} {family}".strip() or abbr
            pos = getattr(row, "position", None)
            finish_pos = int(pos) if pos is not None and pd.notna(pos) else None

            driver_to_team[drv_id] = team
            driver_to_code[drv_id] = abbr
            driver_meta[abbr] = {
                "full_name": full_name,
                "finish_position": finish_pos,
            }

    df = laps_df.copy()
    df["number"] = pd.to_numeric(df["number"], errors="coerce")
    df = df[df["number"].notna()].sort_values(["driverId", "number"]).reset_index(drop=True)

    pit_laps: set[tuple[str, int]] = set()
    if not pits_df.empty:
        pits = pits_df.copy()
        pits["lap"] = pd.to_numeric(pits["lap"], errors="coerce")
        pits = pits[pits["lap"].notna()].sort_values(["driverId", "lap"]).copy()
        pits["lap_int"] = pits["lap"].astype(int)
        pits["stint_start_lap"] = pits["lap_int"] + 1
        pits["NextStint"] = pits.groupby("driverId").cumcount() + 2

        # De-duplicate if multiple pit events somehow share the same start lap
        pits_dedup = pits.drop_duplicates(subset=["driverId", "stint_start_lap"], keep="last")

        df = df.merge(
            pits_dedup[["driverId", "stint_start_lap", "NextStint"]],
            left_on=["driverId", "number"],
            right_on=["driverId", "stint_start_lap"],
            how="left",
        )
        df["Stint"] = df.groupby("driverId")["NextStint"].ffill().fillna(1).astype(int)

        pit_laps = set(zip(pits["driverId"].astype(str), pits["lap_int"])) | set(
            zip(pits["driverId"].astype(str), pits["lap_int"] + 1)
        )
    else:
        df["Stint"] = 1

    df["TyreLife"] = df.groupby(["driverId", "Stint"]).cumcount() + 1
    df["IsPitLap"] = [
        (str(drv_id), int(lap_num)) in pit_laps
        for drv_id, lap_num in zip(df["driverId"], df["number"])
    ]

    df["Driver"] = df["driverId"].map(lambda d: driver_to_code.get(str(d), str(d)[:3].upper()))
    df["Team"] = df["driverId"].map(lambda d: driver_to_team.get(str(d), "Unknown Team"))
    df["LapNumber"] = df["number"].astype(int)
    df["LapTime"] = df["time"]
    df["Compound"] = df["Stint"].map(lambda s: f"STINT {int(s)}")
    df["FreshTyre"] = True
    df["TrackStatus"] = "1"
    df["IsAccurate"] = True

    return df, driver_meta


def load_qatar_race_bundle(year: int) -> dict[str, Any]:
    """Load and cache the Qatar GP Race data bundle via FastF1 Ergast."""
    if year not in SUPPORTED_YEARS:
        raise ValueError(
            f"Unsupported Qatar GP year {year}. Supported seasons: {sorted(SUPPORTED_YEARS)}."
        )

    with _CACHE_LOCK:
        if year in _SESSION_CACHE:
            return _SESSION_CACHE[year]

    ergast = Ergast()
    schedule_df = _to_df(ergast.get_race_schedule(season=year))
    if schedule_df.empty:
        raise ValueError(f"No race schedule found for season {year} in Ergast.")

    qatar_rows = schedule_df[schedule_df["raceName"].str.contains("Qatar", case=False, na=False)]
    if qatar_rows.empty:
        raise ValueError(f"Qatar Grand Prix is not listed on the {year} F1 schedule.")

    race_row = qatar_rows.iloc[0]
    round_num = int(race_row["round"])
    event_name = str(race_row.get("raceName", f"{year} Qatar Grand Prix"))
    circuit_name = str(race_row.get("circuitName", "Lusail International Circuit"))
    race_date_val = race_row.get("raceDate")
    race_date = str(pd.to_datetime(race_date_val).date()) if pd.notna(race_date_val) else None

    if pd.notna(race_date_val) and pd.to_datetime(race_date_val) > pd.Timestamp.today():
        raise ValueError(
            f"The {year} Qatar Grand Prix (Round {round_num}, {race_date}) has not taken place yet."
        )

    laps_raw = _fetch_all_pages(ergast.get_lap_times, season=year, round=round_num, limit=100)
    if laps_raw.empty:
        raise ValueError(
            f"No lap times published yet in Ergast for {year} {event_name} (Round {round_num})."
        )

    pits_raw = _fetch_all_pages(ergast.get_pit_stops, season=year, round=round_num, limit=100)
    results_raw = _fetch_all_pages(ergast.get_race_results, season=year, round=round_num, limit=100)

    laps_df, driver_meta = _reconstruct_laps_from_ergast(laps_raw, pits_raw, results_raw)
    teams = sorted(laps_df["Team"].dropna().astype(str).unique().tolist())
    total_laps = int(laps_df["LapNumber"].max())

    bundle = {
        "year": year,
        "round_number": round_num,
        "race_date": race_date,
        "event_name": event_name,
        "circuit_name": circuit_name,
        "total_race_laps": total_laps,
        "laps_df": laps_df,
        "team_colors": _resolve_team_colors(teams),
        "driver_meta": driver_meta,
    }

    with _CACHE_LOCK:
        _SESSION_CACHE[year] = bundle

    return bundle


def get_qatar_degradation_analysis(
    year: int,
    *,
    fuel_correction: bool = True,
    fuel_effect_per_lap: float = 0.038,
    min_stint_laps: int = 4,
) -> dict[str, Any]:
    """Load the Qatar GP Race session from Ergast and compute tyre degradation metrics."""
    bundle = load_qatar_race_bundle(year)
    config = AnalysisConfig(
        fuel_correction=fuel_correction,
        fuel_effect_per_lap=fuel_effect_per_lap,
        min_stint_laps=min_stint_laps,
    )
    return analyze_race_degradation(
        bundle["laps_df"],
        year=year,
        round_number=bundle["round_number"],
        race_date=bundle["race_date"],
        event_name=bundle["event_name"],
        circuit_name=bundle["circuit_name"],
        data_source="FastF1 Ergast API (Pit-Reconstructed Stints)",
        has_compound_names=False,
        total_race_laps=bundle["total_race_laps"],
        team_colors=bundle["team_colors"],
        driver_meta=bundle["driver_meta"],
        config=config,
    )
