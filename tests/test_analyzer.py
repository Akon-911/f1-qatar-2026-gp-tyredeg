"""Unit and API integration tests for Qatar GP Tyre Degradation Analyzer."""

from __future__ import annotations

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend.deg_analyzer import AnalysisConfig, analyze_race_degradation, export_analysis_to_csv
from backend.fastf1_loader import _reconstruct_laps_from_ergast
from backend.main import app


def _make_synthetic_ergast_inputs() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Build synthetic Ergast lap_times, pit_stops, and race_results DataFrames."""
    results_df = pd.DataFrame(
        [
            {
                "driverId": "max_verstappen",
                "driverCode": "VER",
                "givenName": "Max",
                "familyName": "Verstappen",
                "constructorName": "Red Bull",
                "position": 1,
            },
            {
                "driverId": "perez",
                "driverCode": "PER",
                "givenName": "Sergio",
                "familyName": "Perez",
                "constructorName": "Red Bull",
                "position": 3,
            },
            {
                "driverId": "norris",
                "driverCode": "NOR",
                "givenName": "Lando",
                "familyName": "Norris",
                "constructorName": "McLaren",
                "position": 2,
            },
            {
                "driverId": "piastri",
                "driverCode": "PIA",
                "givenName": "Oscar",
                "familyName": "Piastri",
                "constructorName": "McLaren",
                "position": 4,
            },
        ]
    )

    pits_df = pd.DataFrame(
        [
            {"driverId": "max_verstappen", "stop": 1, "lap": 15},
            {"driverId": "perez", "stop": 1, "lap": 15},
            {"driverId": "norris", "stop": 1, "lap": 14},
            {"driverId": "piastri", "stop": 1, "lap": 14},
        ]
    )

    lap_rows: list[dict] = []
    driver_specs = [
        ("max_verstappen", 15, 86.0, 0.040, 86.4, 0.025),
        ("perez", 15, 86.3, 0.070, 86.7, 0.045),
        ("norris", 14, 85.9, 0.080, 86.2, 0.055),
        ("piastri", 14, 86.1, 0.090, 86.5, 0.065),
    ]
    total_laps = 27
    fuel_gain = 0.038

    for drv_id, pit_lap, b1, s1, b2, s2 in driver_specs:
        for lap in range(1, total_laps + 1):
            if lap <= pit_lap:
                tyre_life = lap
                sec = b1 + s1 * (tyre_life - 1) - (lap - 1) * fuel_gain
            else:
                tyre_life = lap - pit_lap
                sec = b2 + s2 * (tyre_life - 1) - (lap - 1) * fuel_gain

            # Lap 6 is a race-wide Safety Car lap for everyone
            if lap == 6:
                sec += 25.0
            # Pit in-lap and out-lap
            if lap == pit_lap:
                sec += 4.5
            if lap == pit_lap + 1:
                sec += 18.0
            # Single-driver outlier on PER lap 9
            if drv_id == "perez" and lap == 9:
                sec += 7.5

            lap_rows.append(
                {
                    "number": lap,
                    "driverId": drv_id,
                    "position": 1,
                    "time": pd.to_timedelta(sec, unit="s"),
                }
            )

    return pd.DataFrame(lap_rows), pits_df, results_df


def test_ergast_reconstruction_and_fuel_correction() -> None:
    laps_raw, pits_raw, results_raw = _make_synthetic_ergast_inputs()
    laps_df, driver_meta = _reconstruct_laps_from_ergast(laps_raw, pits_raw, results_raw)

    colors = {"Red Bull": "#3671C6", "McLaren": "#FF8000"}

    fuel_on = analyze_race_degradation(
        laps_df,
        year=2026,
        round_number=22,
        total_race_laps=27,
        team_colors=colors,
        driver_meta=driver_meta,
        config=AnalysisConfig(fuel_correction=True, fuel_effect_per_lap=0.038, min_stint_laps=4),
    )
    fuel_off = analyze_race_degradation(
        laps_df,
        year=2026,
        round_number=22,
        total_race_laps=27,
        team_colors=colors,
        driver_meta=driver_meta,
        config=AnalysisConfig(fuel_correction=False, fuel_effect_per_lap=0.038, min_stint_laps=4),
    )

    ver_s1_on = next(s for s in fuel_on["stints"] if s["driver"] == "VER" and s["stint"] == 1)
    ver_s1_off = next(s for s in fuel_off["stints"] if s["driver"] == "VER" and s["stint"] == 1)

    assert ver_s1_on["compound"] == "STINT 1"
    assert ver_s1_on["deg_slope_sec_per_lap"] == pytest.approx(0.040, abs=1e-3)
    assert ver_s1_off["deg_slope_sec_per_lap"] == pytest.approx(0.002, abs=1e-3)

    # Race-wide SC lap 6 must be detected and removed
    assert fuel_on["meta"]["filter_stats"]["excluded_sc_or_slow_laps"] == 4
    assert fuel_on["meta"]["filter_stats"]["excluded_outliers"] >= 1

    leaderboard = fuel_on["team_leaderboard"]
    assert leaderboard[0]["team"] == "Red Bull"
    assert leaderboard[0]["rank"] == 1
    assert leaderboard[1]["team"] == "McLaren"
    assert leaderboard[1]["rank"] == 2


def test_teammate_matched_stint_comparison() -> None:
    laps_raw, pits_raw, results_raw = _make_synthetic_ergast_inputs()
    laps_df, driver_meta = _reconstruct_laps_from_ergast(laps_raw, pits_raw, results_raw)
    result = analyze_race_degradation(laps_df, year=2026, total_race_laps=27, driver_meta=driver_meta)

    rb_cmp = next(c for c in result["teammate_comparisons"] if c["team"] == "Red Bull")
    assert rb_cmp["better_deg_driver"] == "VER"
    matched = {m["compound"]: m for m in rb_cmp["matched_compound_deltas"]}
    assert "STINT 1" in matched
    assert "STINT 2" in matched
    assert matched["STINT 1"]["deg_delta_d1_minus_d2"] < 0


def test_csv_export_contains_expected_headers_and_rows() -> None:
    laps_raw, pits_raw, results_raw = _make_synthetic_ergast_inputs()
    laps_df, driver_meta = _reconstruct_laps_from_ergast(laps_raw, pits_raw, results_raw)
    result = analyze_race_degradation(laps_df, year=2026, round_number=22, total_race_laps=27, driver_meta=driver_meta)

    csv_text = export_analysis_to_csv(result)
    lines = [line for line in csv_text.strip().splitlines() if line]
    assert lines[0].startswith("Year,Round,Session,Team,TeamRank,Driver,FullName,Stint,StintOrCompound")
    assert len(lines) == 1 + len(result["stints"])


def test_api_endpoints_and_race_only_enforcement(monkeypatch: pytest.MonkeyPatch) -> None:
    laps_raw, pits_raw, results_raw = _make_synthetic_ergast_inputs()
    laps_df, driver_meta = _reconstruct_laps_from_ergast(laps_raw, pits_raw, results_raw)
    fake_bundle = {
        "year": 2026,
        "round_number": 22,
        "race_date": "2026-11-29",
        "event_name": "Qatar Grand Prix",
        "circuit_name": "Lusail International Circuit",
        "total_race_laps": 27,
        "laps_df": laps_df,
        "team_colors": {"Red Bull": "#3671C6", "McLaren": "#FF8000"},
        "driver_meta": driver_meta,
    }
    monkeypatch.setattr("backend.fastf1_loader.load_qatar_race_bundle", lambda year: fake_bundle)

    client = TestClient(app)

    assert client.get("/api/health").status_code == 200
    seasons_resp = client.get("/api/seasons")
    assert seasons_resp.status_code == 200
    assert seasons_resp.json()["session_type"] == "R"

    bad_session = client.get("/api/degradation?year=2026&session=Q")
    assert bad_session.status_code == 400

    deg_resp = client.get("/api/degradation?year=2026&fuel_correction=true")
    assert deg_resp.status_code == 200
    payload = deg_resp.json()
    assert payload["meta"]["year"] == 2026
    assert payload["meta"]["round_number"] == 22
    assert len(payload["team_leaderboard"]) == 2
    assert len(payload["teammate_comparisons"]) == 2

    for scope in ("stints", "teams", "teammates"):
        exp = client.get(f"/api/export/csv?year=2026&scope={scope}")
        assert exp.status_code == 200
        assert "text/csv" in exp.headers["content-type"]
        assert f"qatar_gp_2026_race_{scope}" in exp.headers["content-disposition"]

    root_resp = client.get("/")
    assert root_resp.status_code == 200
    assert "Qatar GP Tyre Degradation Analyzer" in root_resp.text
