# Qatar GP Tyre Degradation Analyzer

A full-stack Python + **FastF1 (`Ergast`)** analytics application with a zero-build **HTML, CSS, and JavaScript (+ Chart.js)** frontend for analyzing **Qatar Grand Prix Race** tyre degradation across all teams and teammates—without requiring Formula 1 live-timing portal credentials.

---

## Features

- **Multi-Season Qatar GP Support (Race Only)**: Automatically resolves Qatar GP rounds across `2021`, `2023`, `2024`, `2025`, and `2026` Race (`R`) sessions via `fastf1.ergast.Ergast`. *(No race took place in 2022.)*
- **Pit-Reconstructed Stints & Lap Hygiene**:
  - Reconstructs `Stint` numbers and `TyreLife` from Ergast pit-stop records.
  - Excludes Lap 1 (standing start), pit in-laps and out-laps, race-wide Safety Car / VSC slow laps, and per-stint IQR outliers.
- **Fuel-Load Correction Toggle**: Enabled by default (`0.038 s/lap`, configurable in UI), normalizing lap times to an end-of-race fuel baseline so early and late stints compare fairly.
- **All-Team Ranking & Degradation Curves**: Ranks every constructor by clean-lap-weighted degradation slope (`s/lap`), with stint filter pills and interactive Chart.js scatter + linear trendline overlays.
- **Driver vs. Teammate Comparison**: Side-by-side head-to-head breakdown inside each team, including direct matched-stint comparisons.
- **Full-Grid Strategy Timeline & CSV Export**: Visualizes every driver's stint sequence across the race and exports `stints`, `teams`, or `teammates` reports as CSV files.

---

## Prerequisites

- **Python 3.10+** (with `pip` and `venv`)
- **Internet access** on the first load of a season (to fetch Ergast/Jolpica timing and pit-stop pages; subsequent loads are served from local cache)
- No Node.js or frontend build toolchain required (the frontend is pure HTML, CSS, and ES6 JavaScript loading Chart.js from CDN).

---

## Project Structure

```text
qatar-gp-tyre-deg/
├── backend/
│   ├── __init__.py
│   ├── deg_analyzer.py      # Lap filtering, SC/outlier detection, fuel correction, regression, CSV export
│   ├── fastf1_loader.py     # Paginated Ergast API loader, rate-limit backoff, stint reconstruction, cache
│   └── main.py              # FastAPI server, REST API routes, static frontend mount
├── frontend/
│   ├── index.html           # Dashboard layout
│   ├── styles.css           # Dark telemetry UI styling
│   └── app.js               # API fetching, state management, Chart.js visualizations
├── tests/
│   └── test_analyzer.py     # Unit and FastAPI endpoint tests
├── cache/                   # Created/populated automatically at runtime (FastF1 SQLite + Matplotlib cache)
├── pyproject.toml           # Pytest configuration
└── requirements.txt         # Python dependencies
```

---

## Setup & Installation

### 1. Navigate to the Repository
```bash
cd qatar-gp-tyre-deg
```

### 2. Create and Activate a Virtual Environment

**Linux / macOS:**
```bash
python3 -m venv .venv
source .venv/bin/activate
```

**Windows (PowerShell):**
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

### 3. Install Dependencies
```bash
pip install --upgrade pip
pip install -r requirements.txt
```

---

## Running the Server

Start the FastAPI + static frontend server with Uvicorn from the project root:

```bash
uvicorn backend.main:app --reload --port 8000
```

*(If your virtual environment is not activated, run `.venv/bin/uvicorn backend.main:app --reload --port 8000` on Linux/macOS or `.venv\Scripts\uvicorn backend.main:app --reload --port 8000` on Windows.)*

Once running, open your browser to:

**`http://127.0.0.1:8000`**

> **First-Run Note:** The first time you select an uncached season (e.g., `2026` or `2024`), the backend paginates through Ergast lap-time pages with polite rate-limit pacing, which takes a few seconds. Results are cached locally in `cache/fastf1/fastf1_http_cache.sqlite` and in memory so subsequent loads and parameter toggles are near-instant.

---

## Running Tests

Run the automated unit and API integration tests with `pytest`:

```bash
pytest -v
```

*(Or `.venv/bin/pytest -v` if the virtual environment is not activated.)*

---

## API Endpoints

The backend exposes a JSON REST API alongside the web UI:

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/api/health` | Health check (`{"status": "ok"}`) |
| `GET` | `/api/seasons` | Lists supported Qatar GP Race seasons and local cache status |
| `GET` | `/api/degradation` | Runs degradation analysis (`year`, `session=R`, `fuel_correction`, `fuel_effect_per_lap`, `min_stint_laps`) |
| `GET` | `/api/export/csv` | Downloads CSV report (`year`, `scope=stints\|teams\|teammates`, plus analysis params) |

Interactive Swagger API docs are also available at **`http://127.0.0.1:8000/docs`** while the server is running.

---

## Data Source Notes

- **Stint Labels vs. Tyre Compounds**: Ergast provides official lap times, pit-stop laps, and race results without Pirelli compound names (`SOFT`/`MEDIUM`/`HARD`), so stints are reconstructed from pit stops and labeled `STINT 1`, `STINT 2`, `STINT 3`, etc.
- **Safety Car / VSC Filtering**: Because Ergast does not include live-timing `TrackStatus` flags, the analyzer detects neutralized laps by identifying race-wide lap-time spikes (`> 6.0s` above race median) and excludes them alongside Lap 1, pit laps, and per-stint IQR outliers.
