(() => {
  const siteSelect = document.getElementById("siteSelect");
  const rangeButtons = document.querySelectorAll(".range-btn");
  const chartSubtitle = document.getElementById("chartSubtitle");
  const recentChecksBody = document.getElementById("recentChecksBody");
  const recentChecksSite = document.getElementById("recentChecksSite");
  const autoRefreshToggle = document.getElementById("autoRefreshToggle");
  const lastRefreshedText = document.getElementById("lastRefreshedText");
  const canvas = document.getElementById("responseChart");

  let selectedSiteId = siteSelect && siteSelect.value ? siteSelect.value : null;
  let selectedDays = 1;
  let chartInstance = null;

  function escapeHtml(str) {
    if (str === null || str === undefined) return "";
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function highlightSelectedRow() {
    document.querySelectorAll("#sitesTableBody tr").forEach((tr) => {
      tr.classList.toggle("selected-row", tr.dataset.siteId === String(selectedSiteId));
    });
  }

  function formatTimestamp(ts) {
    if (!ts) return "";
    return ts.slice(5, 16); // MM-DD HH:MM
  }

  function renderChart(payload) {
    if (!canvas || typeof Chart === "undefined") return;

    const history = payload.history || [];
    const labels = history.map((item) => formatTimestamp(item.checked_at));
    const latencies = history.map((item) =>
      item.is_up && item.response_time_ms !== null ? item.response_time_ms : 0
    );
    const pointColors = history.map((item) =>
      item.is_up ? "#22c55e" : "#ef4444"
    );

    if (chartInstance) {
      chartInstance.destroy();
    }

    chartInstance = new Chart(canvas, {
      type: "line",
      data: {
        labels,
        datasets: [
          {
            label: "Response Time (ms)",
            data: latencies,
            borderColor: "#38bdf8",
            backgroundColor: "rgba(56, 189, 248, 0.14)",
            borderWidth: 2,
            fill: true,
            tension: 0.25,
            pointRadius: history.length > 80 ? 2 : 3.5,
            pointBackgroundColor: pointColors,
            pointBorderColor: pointColors,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: {
          mode: "index",
          intersect: false,
        },
        plugins: {
          legend: {
            labels: { color: "#e5e7eb" },
          },
          tooltip: {
            callbacks: {
              afterLabel(ctx) {
                const row = history[ctx.dataIndex];
                if (!row) return "";
                return row.is_up
                  ? `Status: UP (HTTP ${row.status_code ?? "—"})`
                  : `Status: DOWN (${row.error_message || "Failed"})`;
              },
            },
          },
        },
        scales: {
          x: {
            ticks: { color: "#94a3b8", maxTicksLimit: 10 },
            grid: { color: "rgba(148, 163, 184, 0.1)" },
          },
          y: {
            beginAtZero: true,
            ticks: {
              color: "#94a3b8",
              callback: (val) => `${val} ms`,
            },
            grid: { color: "rgba(148, 163, 184, 0.12)" },
          },
        },
      },
    });
  }

  function renderRecentChecks(payload) {
    if (!recentChecksBody) return;
    const rows = payload.recent_checks || [];
    recentChecksSite.textContent = payload.site ? payload.site.name : "—";

    if (!rows.length) {
      recentChecksBody.innerHTML =
        '<tr><td colspan="5" class="muted">No checks recorded in this time range.</td></tr>';
      return;
    }

    recentChecksBody.innerHTML = rows
      .map((row) => {
        const stateBadge = row.is_up
          ? '<span class="badge badge-up">UP</span>'
          : '<span class="badge badge-down">DOWN</span>';
        const code = row.status_code !== null ? row.status_code : "ERR";
        const ms = row.response_time_ms !== null ? `${row.response_time_ms} ms` : "—";
        const note = row.error_message ? escapeHtml(row.error_message) : "OK";
        return `
          <tr>
            <td class="mono">${escapeHtml(row.checked_at)}</td>
            <td>${stateBadge}</td>
            <td class="mono">${escapeHtml(code)}</td>
            <td class="mono">${escapeHtml(ms)}</td>
            <td class="muted">${note}</td>
          </tr>
        `;
      })
      .join("");
  }

  async function loadSiteHistory(siteId, days) {
    if (!siteId) return;
    highlightSelectedRow();
    try {
      const resp = await fetch(`/api/history/${siteId}?days=${days}`);
      if (!resp.ok) return;
      const data = await resp.json();
      const u24 = data.uptime["24h"] !== null ? `${data.uptime["24h"]}%` : "—";
      chartSubtitle.textContent = `${data.site.url} • 24h Uptime: ${u24} • ${data.history.length} check(s)`;
      renderChart(data);
      renderRecentChecks(data);
    } catch (err) {
      console.error("Failed to fetch site history:", err);
    }
  }

  function updateSummaryDom(summary) {
    const stats = summary.stats || {};
    const setText = (id, val) => {
      const el = document.getElementById(id);
      if (el) el.textContent = val;
    };

    setText("kpiTotal", stats.total_sites ?? 0);
    setText("kpiUp", stats.up_count ?? 0);
    setText("kpiDown", stats.down_count ?? 0);
    setText(
      "kpiLatency",
      stats.avg_response_ms !== null && stats.avg_response_ms !== undefined
        ? `${stats.avg_response_ms} ms`
        : "—"
    );
    setText(
      "kpiUptime",
      stats.overall_uptime_24h !== null && stats.overall_uptime_24h !== undefined
        ? `${stats.overall_uptime_24h}%`
        : "—"
    );

    if (lastRefreshedText) {
      lastRefreshedText.textContent = `Updated ${new Date().toLocaleTimeString()}`;
    }
  }

  async function refreshDashboard() {
    try {
      const resp = await fetch("/api/summary");
      if (resp.ok) {
        const data = await resp.json();
        updateSummaryDom(data);
      }
      if (selectedSiteId) {
        await loadSiteHistory(selectedSiteId, selectedDays);
      }
    } catch (err) {
      console.error("Auto-refresh failed:", err);
    }
  }

  // Event listeners
  if (siteSelect) {
    siteSelect.addEventListener("change", () => {
      selectedSiteId = siteSelect.value;
      loadSiteHistory(selectedSiteId, selectedDays);
    });
  }

  document.querySelectorAll(".select-chart-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      selectedSiteId = btn.dataset.siteId;
      if (siteSelect) siteSelect.value = selectedSiteId;
      loadSiteHistory(selectedSiteId, selectedDays);
    });
  });

  rangeButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      rangeButtons.forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      selectedDays = Number(btn.dataset.days) || 1;
      loadSiteHistory(selectedSiteId, selectedDays);
    });
  });

  if (selectedSiteId) {
    loadSiteHistory(selectedSiteId, selectedDays);
  }

  setInterval(() => {
    if (autoRefreshToggle && autoRefreshToggle.checked) {
      refreshDashboard();
    }
  }, 30000);
})();
