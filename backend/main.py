"""FastAPI server for the Qatar GP Tyre Degradation Analyzer."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles

from backend.deg_analyzer import export_analysis_to_csv
from backend.fastf1_loader import get_available_seasons, get_qatar_degradation_analysis

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"

app = FastAPI(
    title="Qatar GP Tyre Degradation Analyzer",
    description="All-team and teammate tyre degradation analytics for Qatar Grand Prix Race sessions.",
    version="1.0.0",
)


def _export_teams_csv(analysis: dict) -> str:
    output = io.StringIO()
    writer = csv.writer(output)
    meta = analysis["meta"]
    writer.writerow(
        [
            "Year",
            "Session",
            "Rank",
            "Team",
            "AvgDegSlopeSecPerLap",
            "AvgPaceSec",
            "AvgBasePaceSec",
            "PaceDeltaToFastestSec",
            "QualifiedStints",
            "CleanLapsUsed",
            "Drivers",
            "FuelCorrectionEnabled",
        ]
    )
    for team in analysis.get("team_leaderboard", []):
        writer.writerow(
            [
                meta["year"],
                meta["session_name"],
                team["rank"] if team["rank"] is not None else "",
                team["team"],
                team["avg_deg_sec_per_lap"] if team["avg_deg_sec_per_lap"] is not None else "",
                team["avg_pace_sec"] if team["avg_pace_sec"] is not None else "",
                team["avg_base_pace_sec"] if team["avg_base_pace_sec"] is not None else "",
                team["pace_delta_to_fastest_sec"] if team["pace_delta_to_fastest_sec"] is not None else "",
                team["qualified_stint_count"],
                team["clean_laps_count"],
                " / ".join(team["drivers"]),
                meta["fuel_correction"],
            ]
        )
    return output.getvalue()


def _export_teammates_csv(analysis: dict) -> str:
    output = io.StringIO()
    writer = csv.writer(output)
    meta = analysis["meta"]
    writer.writerow(
        [
            "Year",
            "Session",
            "Team",
            "Driver",
            "FullName",
            "FinishPosition",
            "AvgDegSlopeSecPerLap",
            "AvgPaceSec",
            "AvgBasePaceSec",
            "QualifiedStints",
            "CleanLapsUsed",
            "BetterDegDriverInTeam",
            "FasterPaceDriverInTeam",
            "TeamDegGapSecPerLap",
            "TeamPaceGapSec",
            "FuelCorrectionEnabled",
        ]
    )
    for team_cmp in analysis.get("teammate_comparisons", []):
        for drv in team_cmp.get("drivers", []):
            writer.writerow(
                [
                    meta["year"],
                    meta["session_name"],
                    team_cmp["team"],
                    drv["driver"],
                    drv["full_name"],
                    drv["finish_position"] if drv["finish_position"] is not None else "",
                    drv["avg_deg_sec_per_lap"],
                    drv["avg_pace_sec"],
                    drv["avg_base_pace_sec"],
                    drv["qualified_stint_count"],
                    drv["clean_laps_count"],
                    team_cmp["better_deg_driver"] or "",
                    team_cmp["faster_pace_driver"] or "",
                    team_cmp["deg_gap_sec_per_lap"] if team_cmp["deg_gap_sec_per_lap"] is not None else "",
                    team_cmp["pace_gap_sec"] if team_cmp["pace_gap_sec"] is not None else "",
                    meta["fuel_correction"],
                ]
            )
    return output.getvalue()


@app.get("/api/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/seasons")
def list_seasons() -> dict[str, object]:
    """Return available Qatar GP seasons (Race sessions only)."""
    return {
        "session_type": "R",
        "session_label": "Race",
        "seasons": get_available_seasons(),
    }


@app.get("/api/degradation")
def get_degradation(
    year: int = Query(default=2026, ge=2021, le=2026),
    session: str = Query(default="R"),
    fuel_correction: bool = Query(default=True),
    fuel_effect_per_lap: float = Query(default=0.038, ge=0.0, le=0.12),
    min_stint_laps: int = Query(default=4, ge=2, le=15),
) -> dict:
    """Analyze Qatar GP Race tyre degradation across all teams and teammates."""
    if session.upper() != "R":
        raise HTTPException(
            status_code=400,
            detail="Only Race ('R') sessions are supported by this application.",
        )

    try:
        return get_qatar_degradation_analysis(
            year=year,
            fuel_correction=fuel_correction,
            fuel_effect_per_lap=fuel_effect_per_lap,
            min_stint_laps=min_stint_laps,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Failed to load {year} Qatar GP Race data from Ergast: {exc}",
        ) from exc


@app.get("/api/export/csv")
def export_csv(
    year: int = Query(default=2026, ge=2021, le=2026),
    scope: Literal["stints", "teams", "teammates"] = Query(default="stints"),
    fuel_correction: bool = Query(default=True),
    fuel_effect_per_lap: float = Query(default=0.038, ge=0.0, le=0.12),
    min_stint_laps: int = Query(default=4, ge=2, le=15),
) -> Response:
    """Download Qatar GP tyre degradation metrics as a CSV file."""
    try:
        analysis = get_qatar_degradation_analysis(
            year=year,
            fuel_correction=fuel_correction,
            fuel_effect_per_lap=fuel_effect_per_lap,
            min_stint_laps=min_stint_laps,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Failed to export {year} Qatar GP data: {exc}",
        ) from exc

    if scope == "teams":
        csv_text = _export_teams_csv(analysis)
    elif scope == "teammates":
        csv_text = _export_teammates_csv(analysis)
    else:
        csv_text = export_analysis_to_csv(analysis)

    suffix = "fuel_corr" if fuel_correction else "raw"
    filename = f"qatar_gp_{year}_race_{scope}_{suffix}.csv"
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
