const state = {
  seasons: [],
  analysis: null,
  selectedCompound: "ALL",
  selectedTeamFocus: "ALL",
  charts: {
    teamRank: null,
    degCurve: null,
    teammateBar: null,
  },
};

const els = {
  seasonSelect: document.getElementById("seasonSelect"),
  fuelToggle: document.getElementById("fuelToggle"),
  fuelToggleLabel: document.getElementById("fuelToggleLabel"),
  fuelEffectInput: document.getElementById("fuelEffectInput"),
  minStintInput: document.getElementById("minStintInput"),
  reloadBtn: document.getElementById("reloadBtn"),
  exportScopeSelect: document.getElementById("exportScopeSelect"),
  exportBtn: document.getElementById("exportBtn"),
  statusBanner: document.getElementById("statusBanner"),
  kpiBestTeam: document.getElementById("kpiBestTeam"),
  kpiBestTeamSub: document.getElementById("kpiBestTeamSub"),
  kpiFastestTeam: document.getElementById("kpiFastestTeam"),
  kpiFastestTeamSub: document.getElementById("kpiFastestTeamSub"),
  kpiCleanLaps: document.getElementById("kpiCleanLaps"),
  kpiFilterDetails: document.getElementById("kpiFilterDetails"),
  kpiRaceInfo: document.getElementById("kpiRaceInfo"),
  kpiRaceInfoSub: document.getElementById("kpiRaceInfoSub"),
  fuelModeNote: document.getElementById("fuelModeNote"),
  stintSectionTitle: document.getElementById("stintSectionTitle"),
  stintSectionSub: document.getElementById("stintSectionSub"),
  compoundFilterBar: document.getElementById("compoundFilterBar"),
  compoundCards: document.getElementById("compoundCards"),
  teamLeaderboardHead: document.getElementById("teamLeaderboardHead"),
  teamLeaderboardBody: document.querySelector("#teamLeaderboardTable tbody"),
  teamFocusSelect: document.getElementById("teamFocusSelect"),
  showTrendlinesCheck: document.getElementById("showTrendlinesCheck"),
  showScatterCheck: document.getElementById("showScatterCheck"),
  teammateGrid: document.getElementById("teammateGrid"),
  strategyTimeline: document.getElementById("strategyTimeline"),
};

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function formatLapTime(seconds) {
  if (seconds === null || seconds === undefined || Number.isNaN(seconds)) return "--";
  const mins = Math.floor(seconds / 60);
  const rem = seconds - mins * 60;
  return `${mins}:${rem.toFixed(3).padStart(6, "0")}`;
}

function formatDeg(slope) {
  if (slope === null || slope === undefined || Number.isNaN(slope)) return "--";
  const sign = slope > 0 ? "+" : "";
  return `${sign}${slope.toFixed(3)} s/lap`;
}

function degClass(slope) {
  if (slope === null || slope === undefined) return "";
  if (slope <= 0.04) return "deg-good";
  if (slope <= 0.08) return "deg-mid";
  return "deg-high";
}

function showStatus(message, type = "loading") {
  els.statusBanner.textContent = message;
  els.statusBanner.className = `status-banner ${type}`;
}

function hideStatus() {
  els.statusBanner.className = "status-banner hidden";
}

function syncFuelUI() {
  const enabled = els.fuelToggle.checked;
  els.fuelToggleLabel.textContent = enabled ? "ON" : "OFF";
  els.fuelToggleLabel.classList.toggle("off", !enabled);
  els.fuelEffectInput.disabled = !enabled;
}

function getQueryParams() {
  return new URLSearchParams({
    year: els.seasonSelect.value || "2026",
    session: "R",
    fuel_correction: String(els.fuelToggle.checked),
    fuel_effect_per_lap: String(els.fuelEffectInput.value || "0.038"),
    min_stint_laps: String(els.minStintInput.value || "4"),
  });
}

function shortLabel(label) {
  if (label.startsWith("STINT ")) {
    return `S${label.replace("STINT ", "")}`;
  }
  return label[0] || "?";
}

async function fetchSeasons() {
  const res = await fetch("/api/seasons");
  if (!res.ok) throw new Error("Failed to load available Qatar GP seasons.");
  const data = await res.json();
  state.seasons = data.seasons || [];

  els.seasonSelect.innerHTML = state.seasons
    .map((s) => {
      const cachedTag = s.cached_locally ? " [Cached]" : "";
      return `<option value="${esc(s.year)}">${esc(s.year)} &mdash; ${esc(s.note)}${esc(cachedTag)}</option>`;
    })
    .join("");

  const preferred = state.seasons.find((s) => s.year === 2026) || state.seasons[0];
  if (preferred) {
    els.seasonSelect.value = String(preferred.year);
  }
}

async function loadAnalysis() {
  const year = els.seasonSelect.value;
  showStatus(
    `Loading ${year} Qatar GP Race data via FastF1 Ergast API (first fetch paginates lap times; cached runs load instantly)...`,
    "loading"
  );
  els.reloadBtn.disabled = true;

  try {
    const res = await fetch(`/api/degradation?${getQueryParams().toString()}`);
    const payload = await res.json();
    if (!res.ok) {
      throw new Error(payload.detail || `Server returned ${res.status}`);
    }
    state.analysis = payload;
    hideStatus();
    renderAll();
  } catch (err) {
    showStatus(`Could not load ${year} Qatar GP Race: ${err.message}`, "error");
  } finally {
    els.reloadBtn.disabled = false;
  }
}

function renderAll() {
  if (!state.analysis) return;
  renderKpis();
  renderCompoundSection();
  populateTeamFocusOptions();
  renderTeamLeaderboard();
  renderDegCurves();
  renderTeammateComparison();
  renderStrategyTimeline();
}

function renderKpis() {
  const { meta, team_leaderboard: teams } = state.analysis;
  const ranked = teams.filter((t) => t.avg_deg_sec_per_lap !== null);

  if (ranked.length > 0) {
    const best = ranked[0];
    els.kpiBestTeam.textContent = best.team;
    els.kpiBestTeam.style.color = best.team_color;
    els.kpiBestTeamSub.textContent = `${formatDeg(best.avg_deg_sec_per_lap)} across ${best.qualified_stint_count} stints`;

    const fastest = [...ranked].sort((a, b) => a.avg_pace_sec - b.avg_pace_sec)[0];
    els.kpiFastestTeam.textContent = fastest.team;
    els.kpiFastestTeam.style.color = fastest.team_color;
    els.kpiFastestTeamSub.textContent = `${formatLapTime(fastest.avg_pace_sec)} avg clean pace`;
  } else {
    els.kpiBestTeam.textContent = "--";
    els.kpiFastestTeam.textContent = "--";
  }

  const fs = meta.filter_stats;
  els.kpiCleanLaps.textContent = `${fs.clean_laps_used} / ${fs.total_recorded_laps}`;
  const scCount = fs.excluded_sc_or_slow_laps || 0;
  els.kpiFilterDetails.textContent = `Excluded ${fs.excluded_non_green_or_pit_or_lap1} pit/lap-1, ${scCount} SC/slow & ${fs.excluded_outliers} outliers`;

  const roundTag = meta.round_number ? `Round ${meta.round_number} · ` : "";
  els.kpiRaceInfo.textContent = `${roundTag}${meta.total_race_laps} Laps`;
  const dateTag = meta.race_date ? `${meta.race_date} · ` : "";
  els.kpiRaceInfoSub.textContent = `${dateTag}${meta.data_source || "FastF1 Ergast"}`;

  els.fuelModeNote.textContent = meta.fuel_correction
    ? `Fuel-corrected pace active (-${meta.fuel_effect_per_lap.toFixed(3)} s/lap burn adjusted)`
    : "Raw green-flag lap times (fuel correction OFF)";
}

function renderCompoundSection() {
  const overview = state.analysis.compound_overview || {};
  const availableKeys = Object.keys(overview);
  const hasCompounds = Boolean(state.analysis.meta?.has_compound_names);

  els.stintSectionTitle.textContent = hasCompounds
    ? "Pirelli Compound Summary"
    : "Stint Degradation Summary";
  els.stintSectionSub.textContent = hasCompounds
    ? "Field-wide degradation rate, pace, and stint longevity by compound"
    : "Field-wide degradation rate, pace, and stint longevity reconstructed from pit stops";

  if (state.selectedCompound !== "ALL" && !availableKeys.includes(state.selectedCompound)) {
    state.selectedCompound = "ALL";
  }

  const filterKeys = ["ALL", ...availableKeys];
  els.compoundFilterBar.innerHTML = filterKeys
    .map((key) => {
      const activeClass = key === state.selectedCompound ? "active" : "";
      return `<button class="filter-pill ${activeClass}" data-compound="${esc(key)}">${esc(key)}</button>`;
    })
    .join("");

  els.compoundCards.innerHTML = availableKeys
    .map((comp) => {
      const c = overview[comp];
      return `
        <div class="compound-card" style="border-top-color: ${esc(c.color)}">
          <div class="compound-card-head">
            <span class="compound-name" style="color: ${esc(c.color)}">${esc(c.compound)}</span>
            <span class="inline-note">${esc(c.stint_count)} stints</span>
          </div>
          <div class="compound-stats">
            <div><span>Avg Deg</span><strong>${esc(formatDeg(c.avg_deg_sec_per_lap))}</strong></div>
            <div><span>Avg Pace</span><strong>${esc(formatLapTime(c.avg_pace_sec))}</strong></div>
            <div><span>Avg Length</span><strong>${esc(c.avg_stint_length)} laps</strong></div>
            <div><span>Max Stint</span><strong>${esc(c.max_stint_length)} laps</strong></div>
          </div>
        </div>
      `;
    })
    .join("");
}

function populateTeamFocusOptions() {
  const prev = state.selectedTeamFocus;
  const teams = state.analysis.team_leaderboard.map((t) => t.team);
  els.teamFocusSelect.innerHTML =
    `<option value="ALL">All Teams</option>` +
    teams.map((t) => `<option value="${esc(t)}">${esc(t)}</option>`).join("");

  if (prev === "ALL" || teams.includes(prev)) {
    els.teamFocusSelect.value = prev;
  } else {
    state.selectedTeamFocus = "ALL";
    els.teamFocusSelect.value = "ALL";
  }
}

function getTeamMetricForSelectedCompound(teamRow) {
  if (state.selectedCompound === "ALL") {
    return {
      deg: teamRow.avg_deg_sec_per_lap,
      pace: teamRow.avg_pace_sec,
      stints: teamRow.qualified_stint_count,
    };
  }
  const compData = teamRow.compounds?.[state.selectedCompound];
  if (!compData) return { deg: null, pace: null, stints: 0 };
  return {
    deg: compData.avg_deg_sec_per_lap,
    pace: compData.avg_pace_sec,
    stints: compData.stint_count,
  };
}

function renderTeamLeaderboard() {
  const teams = [...state.analysis.team_leaderboard];
  const breakdownKeys = Object.keys(state.analysis.compound_overview || {}).slice(0, 4);

  els.teamLeaderboardHead.innerHTML = `
    <tr>
      <th>#</th>
      <th>Team</th>
      <th>Avg Deg (s/lap)</th>
      <th>Avg Pace</th>
      <th>Delta</th>
      ${breakdownKeys.map((k) => `<th>${esc(k)}</th>`).join("")}
      <th>Stints</th>
    </tr>
  `;

  const rows = teams
    .map((t) => {
      const m = getTeamMetricForSelectedCompound(t);
      return { ...t, activeDeg: m.deg, activePace: m.pace, activeStints: m.stints };
    })
    .sort((a, b) => {
      if (a.activeDeg === null && b.activeDeg === null) return a.team.localeCompare(b.team);
      if (a.activeDeg === null) return 1;
      if (b.activeDeg === null) return -1;
      return a.activeDeg - b.activeDeg;
    });

  const validRows = rows.filter((r) => r.activeDeg !== null);
  const fastestActivePace = Math.min(...validRows.map((r) => r.activePace).filter((v) => v !== null));

  els.teamLeaderboardBody.innerHTML = rows
    .map((t, idx) => {
      const rank = t.activeDeg !== null ? idx + 1 : "--";
      const delta =
        t.activePace !== null && Number.isFinite(fastestActivePace)
          ? `+${(t.activePace - fastestActivePace).toFixed(3)}s`
          : "--";
      const breakdownCells = breakdownKeys
        .map((k) => {
          const val = t.compounds?.[k] ? formatDeg(t.compounds[k].avg_deg_sec_per_lap) : "--";
          return `<td>${esc(val)}</td>`;
        })
        .join("");

      return `
        <tr>
          <td><strong>${esc(rank)}</strong></td>
          <td>
            <div class="team-cell">
              <span class="team-dot" style="background:${esc(t.team_color)}"></span>
              <span>${esc(t.team)}</span>
            </div>
          </td>
          <td class="${degClass(t.activeDeg)}">${esc(formatDeg(t.activeDeg))}</td>
          <td>${esc(formatLapTime(t.activePace))}</td>
          <td>${esc(delta)}</td>
          ${breakdownCells}
          <td>${esc(t.activeStints)}</td>
        </tr>
      `;
    })
    .join("");

  if (state.charts.teamRank) state.charts.teamRank.destroy();
  const ctx = document.getElementById("teamRankChart");
  state.charts.teamRank = new Chart(ctx, {
    type: "bar",
    data: {
      labels: validRows.map((r) => r.team),
      datasets: [
        {
          label: `Avg Degradation (s/lap) · ${state.selectedCompound}`,
          data: validRows.map((r) => r.activeDeg),
          backgroundColor: validRows.map((r) => r.team_color),
          borderRadius: 5,
        },
      ],
    },
    options: {
      indexAxis: "y",
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            label: (context) => ` ${formatDeg(context.raw)}`,
          },
        },
      },
      scales: {
        x: {
          title: { display: true, text: "Degradation Slope (sec/lap)", color: "#8f9bb3" },
          grid: { color: "rgba(255,255,255,0.06)" },
          ticks: { color: "#cbd5e1" },
        },
        y: {
          grid: { display: false },
          ticks: { color: "#e6edf7", font: { weight: "600" } },
        },
      },
    },
  });
}

function renderDegCurves() {
  const { stints, lap_points: lapPoints, meta } = state.analysis;
  const showTrendlines = els.showTrendlinesCheck.checked;
  const showScatter = els.showScatterCheck.checked;
  const teamFocus = state.selectedTeamFocus;
  const compFilter = state.selectedCompound;

  const filteredStints = stints.filter((s) => {
    const teamOk = teamFocus === "ALL" || s.team === teamFocus;
    const compOk = compFilter === "ALL" || s.compound === compFilter;
    return teamOk && compOk;
  });

  // When viewing ALL teams at once, keep each team's longest stint per group to avoid overlapping clutter.
  let displayStints = filteredStints;
  if (teamFocus === "ALL" && filteredStints.length > 16) {
    const bestByTeam = new Map();
    for (const s of filteredStints) {
      const key = `${s.team}__${s.compound}`;
      const existing = bestByTeam.get(key);
      if (!existing || s.clean_laps_count > existing.clean_laps_count) {
        bestByTeam.set(key, s);
      }
    }
    displayStints = Array.from(bestByTeam.values());
  }

  const displayKeys = new Set(displayStints.map((s) => `${s.driver}__${s.stint}`));
  const datasets = [];

  if (showScatter) {
    if (teamFocus === "ALL") {
      const pointsByTeam = new Map();
      for (const p of lapPoints) {
        if (!displayKeys.has(`${p.driver}__${p.stint}`)) continue;
        if (!pointsByTeam.has(p.team)) {
          pointsByTeam.set(p.team, { color: p.team_color, data: [] });
        }
        pointsByTeam.get(p.team).data.push({
          x: p.tyre_life,
          y: p.analyzed_lap_sec,
          meta: p,
        });
      }
      for (const [team, info] of pointsByTeam.entries()) {
        datasets.push({
          type: "scatter",
          label: `${team} laps`,
          data: info.data,
          backgroundColor: `${info.color}88`,
          borderColor: info.color,
          pointRadius: 3,
          showLine: false,
        });
      }
    } else {
      const pointsByDriverStint = new Map();
      const colorByDriverStint = new Map();
      for (const s of displayStints) {
        colorByDriverStint.set(`${s.driver}__${s.stint}`, s.compound_color);
      }

      for (const p of lapPoints) {
        if (!displayKeys.has(`${p.driver}__${p.stint}`)) continue;
        const key = `${p.driver} (${p.compound})`;
        if (!pointsByDriverStint.has(key)) {
          pointsByDriverStint.set(key, {
            color: colorByDriverStint.get(`${p.driver}__${p.stint}`) || p.team_color,
            data: [],
          });
        }
        pointsByDriverStint.get(key).data.push({
          x: p.tyre_life,
          y: p.analyzed_lap_sec,
          meta: p,
        });
      }
      for (const [label, info] of pointsByDriverStint.entries()) {
        datasets.push({
          type: "scatter",
          label,
          data: info.data,
          backgroundColor: info.color,
          borderColor: "#0b0e14",
          borderWidth: 1,
          pointRadius: 4,
          showLine: false,
        });
      }
    }
  }

  if (showTrendlines) {
    const driversSeen = new Map();
    for (const s of displayStints) {
      if (!driversSeen.has(s.team)) driversSeen.set(s.team, s.driver);
      const isSecondDriver = driversSeen.get(s.team) !== s.driver;
      const lineColor = teamFocus === "ALL" ? s.team_color : s.compound_color;

      datasets.push({
        type: "line",
        label: `${s.driver} ${s.compound}: ${formatDeg(s.deg_slope_sec_per_lap)}`,
        data: s.trendline.map((pt) => ({ x: pt.tyre_life, y: pt.predicted_sec })),
        borderColor: lineColor,
        backgroundColor: lineColor,
        borderWidth: 2.4,
        borderDash: isSecondDriver ? [6, 4] : [],
        pointRadius: 0,
        tension: 0,
      });
    }
  }

  if (state.charts.degCurve) state.charts.degCurve.destroy();
  const ctx = document.getElementById("degCurveChart");
  const yTitle = meta.fuel_correction
    ? "Fuel-Corrected Lap Time (sec)"
    : "Raw Green-Flag Lap Time (sec)";

  state.charts.degCurve = new Chart(ctx, {
    data: { datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: "nearest", intersect: true },
      plugins: {
        legend: {
          position: "bottom",
          labels: { color: "#cbd5e1", boxWidth: 12, font: { size: 11 } },
        },
        tooltip: {
          callbacks: {
            label: (context) => {
              const raw = context.raw;
              if (raw?.meta) {
                const m = raw.meta;
                return `${m.driver} (${m.team}) · Lap ${m.lap_number} · Tyre Age ${m.tyre_life} (${m.compound}): ${formatLapTime(m.analyzed_lap_sec)}`;
              }
              return `${context.dataset.label}: ${formatLapTime(raw.y)} at Tyre Age ${raw.x}`;
            },
          },
        },
      },
      scales: {
        x: {
          type: "linear",
          title: { display: true, text: "Tyre Age Within Stint (Laps)", color: "#8f9bb3" },
          grid: { color: "rgba(255,255,255,0.06)" },
          ticks: { color: "#cbd5e1", stepSize: 2 },
        },
        y: {
          title: { display: true, text: yTitle, color: "#8f9bb3" },
          grid: { color: "rgba(255,255,255,0.06)" },
          ticks: {
            color: "#cbd5e1",
            callback: (val) => `${Number(val).toFixed(1)}s`,
          },
        },
      },
    },
  });
}

function renderTeammateComparison() {
  const comparisons = state.analysis.teammate_comparisons || [];

  const labels = comparisons.map((c) => c.team);
  const d1Values = comparisons.map((c) => c.drivers[0]?.avg_deg_sec_per_lap ?? null);
  const d2Values = comparisons.map((c) => c.drivers[1]?.avg_deg_sec_per_lap ?? null);
  const d1Labels = comparisons.map((c) => c.drivers[0]?.driver ?? "--");
  const d2Labels = comparisons.map((c) => c.drivers[1]?.driver ?? "--");

  if (state.charts.teammateBar) state.charts.teammateBar.destroy();
  const ctx = document.getElementById("teammateBarChart");
  state.charts.teammateBar = new Chart(ctx, {
    type: "bar",
    data: {
      labels,
      datasets: [
        {
          label: "Driver 1 (Lower Deg in Team)",
          data: d1Values,
          backgroundColor: comparisons.map((c) => c.team_color),
          borderRadius: 4,
        },
        {
          label: "Driver 2 (Teammate)",
          data: d2Values,
          backgroundColor: comparisons.map((c) => `${c.team_color}77`),
          borderColor: comparisons.map((c) => c.team_color),
          borderWidth: 1.5,
          borderRadius: 4,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { labels: { color: "#cbd5e1" } },
        tooltip: {
          callbacks: {
            label: (context) => {
              const drvName = context.datasetIndex === 0 ? d1Labels[context.dataIndex] : d2Labels[context.dataIndex];
              return ` ${drvName}: ${formatDeg(context.raw)}`;
            },
          },
        },
      },
      scales: {
        x: {
          grid: { display: false },
          ticks: { color: "#e6edf7", font: { size: 11 } },
        },
        y: {
          title: { display: true, text: "Avg Degradation (s/lap)", color: "#8f9bb3" },
          grid: { color: "rgba(255,255,255,0.06)" },
          ticks: { color: "#cbd5e1" },
        },
      },
    },
  });

  els.teammateGrid.innerHTML = comparisons
    .map((teamCmp) => {
      const gapBadge =
        teamCmp.deg_gap_sec_per_lap !== null
          ? `Deg gap: ${teamCmp.deg_gap_sec_per_lap.toFixed(3)} s/lap`
          : "Single driver data";

      const driversHtml = teamCmp.drivers
        .slice(0, 2)
        .map((drv) => {
          const isBetterDeg = drv.driver === teamCmp.better_deg_driver && teamCmp.drivers.length > 1;
          const isFaster = drv.driver === teamCmp.faster_pace_driver && teamCmp.drivers.length > 1;
          const badges = [
            isBetterDeg ? `<span class="winner-tag">Lower Deg</span>` : "",
            isFaster ? `<span class="winner-tag">Faster Pace</span>` : "",
          ].join(" ");

          return `
            <div class="driver-box">
              <div class="driver-box-head">
                <span class="driver-abbr">${esc(drv.driver)}</span>
                <div>${badges}</div>
              </div>
              <div class="driver-metrics">
                <div>Avg Deg: <strong class="${degClass(drv.avg_deg_sec_per_lap)}">${esc(formatDeg(drv.avg_deg_sec_per_lap))}</strong></div>
                <div>Avg Pace: <strong>${esc(formatLapTime(drv.avg_pace_sec))}</strong></div>
                <div>Best Lap: <strong>${esc(formatLapTime(drv.best_lap_sec))}</strong></div>
                <div>Stints / Laps: <strong>${esc(drv.qualified_stint_count)} / ${esc(drv.clean_laps_count)}</strong></div>
              </div>
            </div>
          `;
        })
        .join("");

      const sharedHtml = teamCmp.matched_compound_deltas?.length
        ? `
          <div class="shared-compounds">
            ${teamCmp.matched_compound_deltas
              .map(
                (mc) => `
              <div class="shared-row">
                <span class="comp-badge" style="background:${esc(mc.color)}">${esc(mc.compound)}</span>
                <span>${esc(mc.driver_1)}: <strong>${esc(formatDeg(mc.driver_1_deg))}</strong></span>
                <span>vs</span>
                <span>${esc(mc.driver_2)}: <strong>${esc(formatDeg(mc.driver_2_deg))}</strong></span>
              </div>
            `
              )
              .join("")}
          </div>
        `
        : `<div class="shared-compounds"><span class="panel-sub">No shared qualified stints between teammates</span></div>`;

      return `
        <article class="teammate-card" style="border-left-color: ${esc(teamCmp.team_color)}">
          <div class="teammate-card-header">
            <span class="teammate-card-title">${esc(teamCmp.team)}</span>
            <span class="teammate-gap-pill">${esc(gapBadge)}</span>
          </div>
          <div class="driver-pair">${driversHtml}</div>
          ${sharedHtml}
        </article>
      `;
    })
    .join("");
}

function renderStrategyTimeline() {
  const { strategy_timeline: timeline, meta } = state.analysis;
  const maxLaps = meta.total_race_laps || 57;

  els.strategyTimeline.innerHTML = timeline
    .map((drv) => {
      const posLabel = drv.finish_position ? `P${drv.finish_position}` : "--";
      const barsHtml = drv.stints
        .map((s) => {
          const widthPct = Math.max(2, (s.total_laps / maxLaps) * 100);
          const degInfo = s.deg_slope_sec_per_lap !== null ? ` · Deg ${formatDeg(s.deg_slope_sec_per_lap)}` : "";
          const title = `${drv.driver} (${drv.team}) · ${s.compound} · Laps ${s.start_lap}-${s.end_lap} (${s.total_laps}L)${degInfo}`;
          return `
            <div
              class="stint-bar"
              style="width: ${widthPct.toFixed(2)}%; background: ${esc(s.compound_color)}"
              title="${esc(title)}"
            >
              ${s.total_laps >= 4 ? `${esc(shortLabel(s.compound))} ${esc(s.total_laps)}L` : ""}
            </div>
          `;
        })
        .join("");

      return `
        <div class="timeline-row">
          <div class="timeline-driver" title="${esc(drv.full_name)} (${esc(drv.team)})">
            <span class="timeline-pos">${esc(posLabel)}</span>
            <span class="team-dot" style="background:${esc(drv.team_color)}"></span>
            <strong>${esc(drv.driver)}</strong>
            <span style="color:var(--muted); font-size:0.74rem">${esc(drv.team)}</span>
          </div>
          <div class="timeline-track">${barsHtml}</div>
          <div class="timeline-laps">${esc(drv.total_race_laps)}L</div>
        </div>
      `;
    })
    .join("");
}

function bindEvents() {
  els.fuelToggle.addEventListener("change", () => {
    syncFuelUI();
    loadAnalysis();
  });

  els.seasonSelect.addEventListener("change", loadAnalysis);
  els.reloadBtn.addEventListener("click", loadAnalysis);

  els.compoundFilterBar.addEventListener("click", (evt) => {
    const btn = evt.target.closest(".filter-pill");
    if (!btn) return;
    state.selectedCompound = btn.dataset.compound;
    renderCompoundSection();
    renderTeamLeaderboard();
    renderDegCurves();
  });

  els.teamFocusSelect.addEventListener("change", (evt) => {
    state.selectedTeamFocus = evt.target.value;
    renderDegCurves();
  });

  els.showTrendlinesCheck.addEventListener("change", renderDegCurves);
  els.showScatterCheck.addEventListener("change", renderDegCurves);

  els.exportBtn.addEventListener("click", () => {
    const params = getQueryParams();
    params.set("scope", els.exportScopeSelect.value || "stints");
    window.location.href = `/api/export/csv?${params.toString()}`;
  });
}

async function init() {
  syncFuelUI();
  bindEvents();
  try {
    await fetchSeasons();
    await loadAnalysis();
  } catch (err) {
    showStatus(`Initialization error: ${err.message}`, "error");
  }
}

init();
