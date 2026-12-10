/* ==========================================================================
   LASSO Home Page (Academic Research Interface)
   - Full top-to-bottom academic layout (no top blue border, no side gaps or shadows)
   - Header Actions (with icons):
       1. GitLab Repository
       2. Try Out
       3. View Evaluation Results
       4. Paper (Coming Soon)
   - Prominent 50/50 Connected Custom Tabs:
       * Equivalence Refutation | Test Your Query (connected directly to panel)
   - Live SQL Syntax-Highlighted Input Editors (Schema, Reference SQL, Candidate SQL)
   - Collapse for showing/hiding tables and hiding non-refuting datasets initially
   ========================================================================== */

(function () {
  const e = React.createElement;
  const { useState, useEffect, useLayoutEffect, useRef } = React;
  const {
    ConfigProvider,
    Button,
    Select,
    Checkbox,
    Tag,
    Table,
    Collapse,
    Alert,
    Modal,
    Space,
    message,
  } = antd;

  const PAPER_URL = "https://arxiv.org/abs/2610.38294";
  const REPO_URL = "https://github.com/xdata-lasso/lasso";
  const LASSO_GOLD_CEX_URL =
    "https://github.com/xdata-lasso/lasso/tree/main/experiments/results/reproducible_cex/lasso_gold";
  const LASSO_EXCLUSIVE_CEX_URL =
    "https://github.com/xdata-lasso/lasso/tree/main/experiments/results/lasso_exclusive";

  function GitHubIcon({ size = 16 }) {
    return e(
      "svg",
      {
        width: size,
        height: size,
        viewBox: "0 0 24 24",
        fill: "currentColor",
        style: { flexShrink: 0 },
      },
      e("path", {
        d: "M12 0C5.37 0 0 5.37 0 12c0 5.31 3.435 9.795 8.205 11.385.6.105.825-.255.825-.57 0-.285-.015-1.23-.015-2.235-3.015.555-3.795-.735-4.035-1.41-.135-.345-.72-1.41-1.23-1.695-.42-.225-1.02-.78-.015-.795.945-.015 1.62.87 1.845 1.23 1.08 1.815 2.805 1.305 3.495.99.105-.78.42-1.305.765-1.605-2.67-.3-5.46-1.335-5.46-5.925 0-1.305.465-2.385 1.23-3.225-.12-.3-.54-1.53.12-3.18 0 0 1.005-.315 3.3 1.23.96-.27 1.98-.405 3-.405s2.04.135 3 .405c2.295-1.56 3.3-1.23 3.3-1.23.66 1.65.24 2.88.12 3.18.765.84 1.23 1.905 1.23 3.225 0 4.605-2.805 5.625-5.475 5.925.435.375.81 1.095.81 2.22 0 1.605-.015 2.895-.015 3.3 0 .315.225.69.825.57A12.02 12.02 0 0 0 24 12c0-6.63-5.37-12-12-12z",
      })
    );
  }

  function TryOutIcon({ size = 16 }) {
    return e(
      "svg",
      {
        width: size,
        height: size,
        viewBox: "0 0 24 24",
        fill: "none",
        stroke: "currentColor",
        strokeWidth: "2",
        strokeLinecap: "round",
        strokeLinejoin: "round",
        style: { flexShrink: 0 },
      },
      e("polygon", { points: "5 3 19 12 5 21 5 3" })
    );
  }

  function ResultsChartIcon({ size = 16 }) {
    return e(
      "svg",
      {
        width: size,
        height: size,
        viewBox: "0 0 24 24",
        fill: "none",
        stroke: "currentColor",
        strokeWidth: "2",
        strokeLinecap: "round",
        strokeLinejoin: "round",
        style: { flexShrink: 0 },
      },
      e("line", { x1: "18", y1: "20", x2: "18", y2: "10" }),
      e("line", { x1: "12", y1: "20", x2: "12", y2: "4" }),
      e("line", { x1: "6", y1: "20", x2: "6", y2: "14" })
    );
  }

  function PaperDocIcon({ size = 16 }) {
    return e(
      "svg",
      {
        width: size,
        height: size,
        viewBox: "0 0 24 24",
        fill: "none",
        stroke: "currentColor",
        strokeWidth: "2",
        strokeLinecap: "round",
        strokeLinejoin: "round",
        style: { flexShrink: 0 },
      },
      e("path", { d: "M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" }),
      e("polyline", { points: "14 2 14 8 20 8" }),
      e("line", { x1: "16", y1: "13", x2: "8", y2: "13" }),
      e("line", { x1: "16", y1: "17", x2: "8", y2: "17" })
    );
  }

  const OVERALL_REF_DATA = [
    { label: "LASSO-CC", neq: 24899, rate: 68.0, color: "#1e40af", costStr: "" },
    { label: "gemini-4-argon-medium-er", neq: 22133, rate: 60.4, color: "#22c55e", costStr: "($139.06)" },
    { label: "gemini-4-argon-high-er", neq: 21943, rate: 59.9, color: "#22c55e", costStr: "($567.37)" },
    { label: "gemini-4-argon-low-er", neq: 21544, rate: 58.8, color: "#22c55e", costStr: "($90.36)" },
    { label: "LASSO", neq: 21348, rate: 58.3, color: "#3b82f6", costStr: "" },
    { label: "gemini-4-argon-low-tdg", neq: 20864, rate: 57.0, color: "#15803d", costStr: "($109.35)" },
    { label: "gemini-4-argon-high-tdg", neq: 20746, rate: 56.6, color: "#15803d", costStr: "($378.90)" },
    { label: "gemini-4-argon-medium-tdg", neq: 20421, rate: 55.7, color: "#15803d", costStr: "($106.71)" },
    { label: "SQLWitness", neq: 16252, rate: 44.4, color: "#dc2626", costStr: "" },
    { label: "ParSEval", neq: 12760, rate: 34.8, color: "#ea580c", costStr: "" },
    { label: "Polygon", neq: 9177, rate: 25.1, color: "#7c3aed", costStr: "" },
    { label: "SpotIT", neq: 3293, rate: 9.0, color: "#c026d3", costStr: "" },
    { label: "XData-CC", neq: 472, rate: 1.3, color: "#92400e", costStr: "" },
    { label: "XData", neq: 441, rate: 1.2, color: "#0d9488", costStr: "" },
    { label: "ParSEval-TDG", neq: 66, rate: 0.2, color: "#eab308", costStr: "" },
  ];

  const OVERALL_TIME_DATA = [
    { label: "LASSO", avgTime: 0.06, avgTimeStr: "0.06s", color: "#3b82f6" },
    { label: "LASSO-CC", avgTime: 0.14, avgTimeStr: "0.14s", color: "#1e40af" },
    { label: "ParSEval-TDG", avgTime: 0.19, avgTimeStr: "0.19s", color: "#eab308" },
    { label: "SQLWitness", avgTime: 0.88, avgTimeStr: "0.88s", color: "#dc2626" },
    { label: "Polygon", avgTime: 2.1, avgTimeStr: "2.10s", color: "#7c3aed" },
    { label: "XData", avgTime: 2.48, avgTimeStr: "2.48s", color: "#0d9488" },
    { label: "XData-CC", avgTime: 3.65, avgTimeStr: "3.65s", color: "#92400e" },
    { label: "ParSEval", avgTime: 3.72, avgTimeStr: "3.72s", color: "#ea580c" },
    { label: "gemini-4-argon-medium-tdg", avgTime: 5.22, avgTimeStr: "5.22s", color: "#15803d" },
    { label: "gemini-4-argon-low-tdg", avgTime: 5.28, avgTimeStr: "5.28s", color: "#15803d" },
    { label: "gemini-4-argon-low-er", avgTime: 11.49, avgTimeStr: "11.49s", color: "#22c55e" },
    { label: "gemini-4-argon-medium-er", avgTime: 13.18, avgTimeStr: "13.18s", color: "#22c55e" },
    { label: "gemini-4-argon-high-tdg", avgTime: 17.8, avgTimeStr: "17.80s", color: "#15803d" },
    { label: "SpotIT", avgTime: 27.61, avgTimeStr: "27.61s", color: "#c026d3" },
    { label: "gemini-4-argon-high-er", avgTime: 31.07, avgTimeStr: "31.07s", color: "#22c55e" },
  ];

  function createMutedHatchPattern(ctx, accentHex) {
    if (typeof document === "undefined") return "#f1f5f9";
    const tile = document.createElement("canvas");
    tile.width = 8;
    tile.height = 8;
    const tctx = tile.getContext("2d");
    if (!tctx) return "#f1f5f9";

    tctx.fillStyle = "#f1f5f9";
    tctx.fillRect(0, 0, 8, 8);
    if (accentHex) {
      tctx.fillStyle = hexToRgba(accentHex, 0.08);
      tctx.fillRect(0, 0, 8, 8);
    }

    tctx.strokeStyle = "rgba(148, 163, 184, 0.45)";
    tctx.lineWidth = 1;
    tctx.beginPath();
    tctx.moveTo(-2, 2);
    tctx.lineTo(2, -2);
    tctx.moveTo(0, 8);
    tctx.lineTo(8, 0);
    tctx.moveTo(6, 10);
    tctx.lineTo(10, 6);
    tctx.stroke();

    return ctx.createPattern(tile, "repeat") || "#f1f5f9";
  }

  const BarValueLabelsPlugin = {
    id: "barValueLabels",
    afterDatasetsDraw(chart) {
      const { ctx } = chart;
      const meta = chart.getDatasetMeta(0);
      if (!meta || !meta.data) return;
      const dataset = chart.data.datasets[0];
      const rawLabels = dataset.displayLabels || [];
      const statusBadges = dataset.statusBadges || [];
      const mutedFlags = dataset.mutedFlags || [];
      const dashedBorders = dataset.dashedBorderColors || [];
      const isHorizontal = chart.options.indexAxis === "y";

      const drawPill = (x, centerY, pill) => {
        ctx.save();
        ctx.font = isHorizontal
          ? '700 10.5px "Plus Jakarta Sans", -apple-system, sans-serif'
          : '700 9.5px "Plus Jakarta Sans", -apple-system, sans-serif';
        const padX = isHorizontal ? 6 : 5;
        const pillH = isHorizontal ? 17 : 15;
        const textW = ctx.measureText(pill.text).width;
        const pillW = textW + padX * 2;
        const topY = centerY - pillH / 2;
        const r = 3.5;

        ctx.beginPath();
        if (typeof ctx.roundRect === "function") {
          ctx.roundRect(x, topY, pillW, pillH, r);
        } else {
          ctx.rect(x, topY, pillW, pillH);
        }
        ctx.fillStyle = pill.bg;
        ctx.fill();
        ctx.lineWidth = 1;
        if (pill.dashed) {
          ctx.setLineDash([2.5, 2]);
        }
        ctx.strokeStyle = pill.border;
        ctx.stroke();
        ctx.setLineDash([]);

        ctx.fillStyle = pill.fg;
        ctx.textAlign = "left";
        ctx.textBaseline = "middle";
        ctx.fillText(pill.text, x + padX, centerY + 0.5);
        ctx.restore();
      };

      ctx.save();
      meta.data.forEach((bar, idx) => {
        if (!isHorizontal && mutedFlags[idx] && Number.isFinite(bar.y) && Number.isFinite(bar.base)) {
          const barH = bar.base - bar.y;
          if (barH > 1.5 && bar.width > 2) {
            ctx.save();
            ctx.beginPath();
            const left = bar.x - bar.width / 2;
            const r = Math.min(3.5, bar.width / 2, barH / 2);
            if (typeof ctx.roundRect === "function") {
              ctx.roundRect(left, bar.y, bar.width, barH, [r, r, 0, 0]);
            } else {
              ctx.rect(left, bar.y, bar.width, barH);
            }
            ctx.setLineDash([3, 2.5]);
            ctx.lineWidth = 1.25;
            ctx.strokeStyle = dashedBorders[idx] || "#94a3b8";
            ctx.stroke();
            ctx.restore();
          }
        }

        const txt = rawLabels[idx] !== undefined ? String(rawLabels[idx]) : String(dataset.data[idx] ?? "");
        const pill = statusBadges[idx] || null;
        if (!txt && !pill) return;
        const costMatch = txt.match(/^(.*?\s+)(\(\$[^)]+\))$/);
        if (isHorizontal) {
          const barX = Number.isFinite(bar.x) ? bar.x : (chart.chartArea ? chart.chartArea.left : 0);
          ctx.textAlign = "left";
          ctx.textBaseline = "middle";
          if (costMatch) {
            const basePart = costMatch[1];
            const costPart = costMatch[2];
            ctx.font = '600 11px "Plus Jakarta Sans", -apple-system, sans-serif';
            ctx.fillStyle = "#0f172a";
            ctx.fillText(basePart, barX + 6, bar.y);
            const baseWidth = ctx.measureText(basePart).width;
            ctx.font = '700 11px "Plus Jakarta Sans", -apple-system, sans-serif';
            ctx.fillStyle = "#c2410c";
            ctx.fillText(costPart, barX + 6 + baseWidth, bar.y);
          } else {
            let nextX = barX + 6;
            if (txt) {
              ctx.font = '600 11.5px "Plus Jakarta Sans", -apple-system, sans-serif';
              ctx.fillStyle = "#0f172a";
              ctx.fillText(txt, nextX, bar.y);
              nextX += ctx.measureText(txt).width + 7;
            }
            if (pill) {
              drawPill(nextX, bar.y, pill);
            }
          }
        } else {
          const isMuted = Boolean(mutedFlags[idx]);
          ctx.textAlign = "center";
          ctx.textBaseline = "bottom";
          if (txt) {
            ctx.font = `${isMuted ? "500" : "600"} 10.5px "Plus Jakarta Sans", -apple-system, sans-serif`;
            ctx.fillStyle = isMuted ? "#64748b" : "#0f172a";
            ctx.fillText(txt, bar.x, bar.y - 3);
          }
          if (pill) {
            ctx.save();
            ctx.font = '700 9.5px "Plus Jakarta Sans", -apple-system, sans-serif';
            const pillW = ctx.measureText(pill.text).width + 10;
            ctx.restore();
            const pillCenterY = txt ? bar.y - 22 : bar.y - 10;
            drawPill(bar.x - pillW / 2, pillCenterY, pill);
          }
        }
      });
      ctx.restore();
    },
  };

  function BarChartCanvas({ labels, values, displayLabels, statusBadges = null, tooltipNotes = null, mutedFlags = null, accentColors = null, colors, borderColors = null, horizontal = false, compact = false, height = 260, yMax = null, logScale = false, rightPadding = 120 }) {
    const canvasRef = useRef(null);
    const chartRef = useRef(null);

    useEffect(() => {
      if (!canvasRef.current || typeof Chart === "undefined") return;
      if (chartRef.current) {
        chartRef.current.destroy();
        chartRef.current = null;
      }

      const ctx = canvasRef.current.getContext("2d");
      const finiteVals = values.filter((v) => typeof v === "number" && Number.isFinite(v));
      const maxVal = finiteVals.length ? Math.max(...finiteVals, 0.05) : 1;

      const resolvedBgColors = colors.map((col, idx) => {
        if (mutedFlags && mutedFlags[idx]) {
          const acc = accentColors && accentColors[idx] ? accentColors[idx] : null;
          return createMutedHatchPattern(ctx, acc);
        }
        return col;
      });
      const resolvedBorderWidths = mutedFlags
        ? mutedFlags.map((m) => (m ? 0 : 1.5))
        : 1.5;
      const dashedBorderColors = mutedFlags
        ? mutedFlags.map((m, idx) =>
            m
              ? accentColors && accentColors[idx]
                ? hexToRgba(accentColors[idx], 0.5)
                : "#94a3b8"
              : null
          )
        : null;

      const valueScaleConfig = logScale
        ? {
            type: "logarithmic",
            grid: { display: false },
            ticks: {
              font: { family: '"Plus Jakarta Sans", sans-serif', size: compact ? 10.5 : 11 },
              color: "#334155",
              callback: function (val) {
                if ([0.01, 0.1, 1, 10, 100, 1000].includes(val)) return val + "s";
                return "";
              },
            },
          }
        : {
            beginAtZero: true,
            suggestedMax: yMax || maxVal * 1.18,
            grid: { display: false },
            ticks: {
              font: { family: '"Plus Jakarta Sans", sans-serif', size: compact ? 10.5 : 11 },
              color: "#334155",
              ...(compact ? { maxTicksLimit: 6 } : {}),
            },
          };

      const categoryScaleConfig = {
        grid: { display: false },
        ticks: {
          font: { family: '"Plus Jakarta Sans", sans-serif', size: compact ? 10.5 : 11.5, weight: "600" },
          color: mutedFlags
            ? function (tickCtx) {
                return mutedFlags[tickCtx.index] ? "#64748b" : "#0f172a";
              }
            : "#0f172a",
          autoSkip: false,
        },
      };

      chartRef.current = new Chart(ctx, {
        type: "bar",
        plugins: [BarValueLabelsPlugin],
        data: {
          labels,
          datasets: [
            {
              data: values,
              displayLabels,
              statusBadges,
              mutedFlags,
              dashedBorderColors,
              backgroundColor: resolvedBgColors,
              borderColor: borderColors || colors,
              borderWidth: resolvedBorderWidths,
              borderRadius: compact ? 3.5 : 4,
              ...(compact
                ? { categoryPercentage: 0.82, barPercentage: 0.88, maxBarThickness: 38 }
                : { maxBarThickness: horizontal ? 22 : 28 }),
            },
          ],
        },
        options: {
          indexAxis: horizontal ? "y" : "x",
          responsive: true,
          maintainAspectRatio: false,
          animation: false,
          layout: {
            padding: horizontal
              ? { top: 4, right: rightPadding, bottom: 4, left: 4 }
              : { top: statusBadges ? 32 : 22, right: 8, bottom: 2, left: 2 },
          },
          plugins: {
            legend: { display: false },
            tooltip: {
              callbacks: {
                label: function (context) {
                  const i = context.dataIndex;
                  const base = displayLabels && displayLabels[i]
                    ? displayLabels[i]
                    : String(context.raw);
                  const badgeTxt = statusBadges && statusBadges[i] ? ` [${statusBadges[i].text}]` : "";
                  const note = tooltipNotes && tooltipNotes[i] ? ` — ${tooltipNotes[i]}` : "";
                  return `${base}${badgeTxt}${note}`;
                },
              },
            },
          },
          scales: horizontal
            ? { x: valueScaleConfig, y: categoryScaleConfig }
            : { x: categoryScaleConfig, y: valueScaleConfig },
        },
      });

      return () => {
        if (chartRef.current) {
          chartRef.current.destroy();
          chartRef.current = null;
        }
      };
    }, [labels, values, displayLabels, statusBadges, tooltipNotes, mutedFlags, accentColors, colors, borderColors, horizontal, compact, yMax, logScale, rightPadding]);

    return e(
      "div",
      { style: { position: "relative", height: height + "px", width: "100%" } },
      e("canvas", { ref: canvasRef })
    );
  }

  function OverallBenchmarkChartsBox() {
    const [showPercent, setShowPercent] = useState(false);
    const [logScaleTime, setLogScaleTime] = useState(false);
    const chartH = Math.max(320, OVERALL_REF_DATA.length * 24 + 34);

    return e(
      "div",
      { className: "chart-pair-box", style: { marginBottom: 32 } },
      e(
        "div",
        {
          className: "chart-pair-header",
          style: { flexWrap: "wrap", gap: 12 },
        },
        e(
          "div",
          null,
          e("h3", null, "Overall Benchmark Suite (36,634 Query Pairs)"),
          e("span", { style: { fontSize: "12.5px", color: "#475569" } }, "Aggregated across all 12 benchmarks")
        ),
        e(
          Space,
          { size: 16, wrap: true },
          e(
            Checkbox,
            {
              checked: showPercent,
              onChange: (ev) => setShowPercent(ev.target.checked),
              style: { fontWeight: 600, fontSize: "12.5px" },
            },
            "Show as %"
          ),
          e(
            Checkbox,
            {
              checked: logScaleTime,
              onChange: (ev) => setLogScaleTime(ev.target.checked),
              style: { fontWeight: 600, fontSize: "12.5px" },
            },
            "Log Scale Time"
          ),
          e(
            "a",
            { href: "/results", style: { fontWeight: 700, fontSize: "13px" } },
            "Full Results & 12 Benchmarks \u2192"
          )
        )
      ),
      e(
        "div",
        { className: "chart-pair-grid" },
        e(
          "div",
          { className: "sub-chart-panel" },
          e(
            "h4",
            null,
            showPercent
              ? "Overall Refutation Rate (%) (Higher is Better)"
              : "Overall Confirmed Refutations (NEQ Count, Higher is Better)"
          ),
          e(BarChartCanvas, {
            labels: OVERALL_REF_DATA.map((d) => d.label),
            values: OVERALL_REF_DATA.map((d) => (showPercent ? d.rate : d.neq)),
            displayLabels: OVERALL_REF_DATA.map((d) => {
              const base = showPercent ? `${d.rate.toFixed(1)}%` : d.neq.toLocaleString();
              return d.costStr ? `${base} ${d.costStr}` : base;
            }),
            colors: OVERALL_REF_DATA.map((d) => d.color),
            horizontal: true,
            height: chartH,
            yMax: showPercent ? 100 : null,
          })
        ),
        e(
          "div",
          { className: "sub-chart-panel" },
          e("h4", null, "Overall Average Time per Refutation (seconds, Lower is Faster)"),
          e(BarChartCanvas, {
            labels: OVERALL_TIME_DATA.map((d) => d.label),
            values: OVERALL_TIME_DATA.map((d) => d.avgTime),
            displayLabels: OVERALL_TIME_DATA.map((d) => d.avgTimeStr),
            colors: OVERALL_TIME_DATA.map((d) => d.color),
            horizontal: true,
            height: chartH,
            logScale: logScaleTime,
          })
        )
      )
    );
  }

  const ER_BASELINE_SPECS = [
    { id: "sqlwitness", label: "SQLWitness", color: "#dc2626", requiresKey: false },
    { id: "polygon", label: "Polygon", color: "#7c3aed", requiresKey: false },
    { id: "xdata", label: "XData", color: "#0d9488", requiresKey: false },
    { id: "parseval", label: "ParSEval", color: "#ea580c", requiresKey: false },
    { id: "spotit", label: "SpotIT", color: "#c026d3", requiresKey: false },
    { id: "gemini-er", label: "Gemini-ER", color: "#22c55e", requiresKey: true },
  ];

  function formatToolSeconds(sec) {
    if (sec === null || sec === undefined || !Number.isFinite(Number(sec))) return "";
    const val = Number(sec);
    if (val < 1.0) return `${val.toFixed(3)}s`;
    return `${val.toFixed(2)}s`;
  }

  function hexToRgba(hex, alpha) {
    const clean = String(hex || "#64748b").replace("#", "");
    if (clean.length !== 6) return hex;
    const r = parseInt(clean.slice(0, 2), 16);
    const g = parseInt(clean.slice(2, 4), 16);
    const b = parseInt(clean.slice(4, 6), 16);
    return `rgba(${r}, ${g}, ${b}, ${alpha})`;
  }

  function makeVerdictBadge(isNeq, verdictStr, status) {
    if (status === "queued") {
      return { text: "Queued", bg: "#f8fafc", border: "#cbd5e1", fg: "#94a3b8", dashed: true };
    }
    if (status === "running") {
      return { text: "Running", bg: "#eff6ff", border: "#93c5fd", fg: "#1d4ed8", dashed: false };
    }
    if (status === "timeout") {
      return { text: "Timeout", bg: "#f8fafc", border: "#cbd5e1", fg: "#64748b", dashed: true };
    }
    if (status === "error") {
      return { text: "Failed", bg: "#f8fafc", border: "#cbd5e1", fg: "#94a3b8", dashed: true };
    }
    if (isNeq) {
      const label = verdictStr === "NEQ_SCO" ? "\u2713 NEQ*" : "\u2713 NEQ";
      return { text: label, bg: "#dcfce7", border: "#16a34a", fg: "#15803d", dashed: false };
    }
    return {
      text: "No CEX",
      bg: "#f1f5f9",
      border: "#cbd5e1",
      fg: "#64748b",
      dashed: true,
    };
  }

  function ErToolTimingChartBox({
    lassoElapsedMs,
    lassoVerdict = "NEQ",
    lassoCcElapsedMs = null,
    lassoCcVerdict = null,
    predElapsedMs = null,
    baselineTimings = {},
    baselinesRunning = false,
  }) {
    const lassoColor = "#3b82f6";
    const lassoCcColor = "#1e40af";

    const lassoSec = Math.max(0.0001, Number(lassoElapsedMs || 0) / 1000.0);
    const lassoIsNeq = String(lassoVerdict || "").startsWith("NEQ");

    const effCcMs =
      lassoCcElapsedMs !== null && lassoCcElapsedMs !== undefined
        ? Number(lassoCcElapsedMs)
        : Number(lassoElapsedMs || 0) + Number(predElapsedMs || 0);
    const lassoCcSec = Math.max(lassoSec, effCcMs / 1000.0);
    const effCcVerdict = lassoCcVerdict || lassoVerdict;
    const lassoCcIsNeq = String(effCcVerdict || "").startsWith("NEQ");
    const predSec =
      predElapsedMs !== null && predElapsedMs !== undefined
        ? Math.max(0, Number(predElapsedMs) / 1000.0)
        : Math.max(0, lassoCcSec - lassoSec);

    const entries = [
      {
        id: "lasso",
        label: "LASSO",
        fillColor: lassoColor,
        borderColor: lassoColor,
        accentColor: lassoColor,
        isMuted: !lassoIsNeq,
        status: "completed",
        isNeq: lassoIsNeq,
        verdict: lassoVerdict,
        timeSec: lassoSec,
        displayLabel: formatToolSeconds(lassoSec),
        badge: makeVerdictBadge(lassoIsNeq, lassoVerdict, "completed"),
        note: lassoIsNeq
          ? "1-way (reference query only) · Confirmed NEQ; generation time excludes execution testing"
          : `1-way (reference query only) · No counterexample found (${lassoVerdict || "EQ_EXEC"}); generation time excludes execution testing`,
        sortGroup: lassoIsNeq ? 0 : 1,
      },
      {
        id: "lasso_cc",
        label: "LASSO-CC",
        fillColor: lassoCcColor,
        borderColor: lassoCcColor,
        accentColor: lassoCcColor,
        isMuted: !lassoCcIsNeq,
        status: "completed",
        isNeq: lassoCcIsNeq,
        verdict: effCcVerdict,
        timeSec: lassoCcSec,
        displayLabel: formatToolSeconds(lassoCcSec),
        badge: makeVerdictBadge(lassoCcIsNeq, effCcVerdict, "completed"),
        note: lassoCcIsNeq
          ? `2-way (reference ${formatToolSeconds(lassoSec)} + candidate ${formatToolSeconds(predSec)}) · Confirmed NEQ; generation time excludes execution testing`
          : `2-way (reference ${formatToolSeconds(lassoSec)} + candidate ${formatToolSeconds(predSec)}) · No counterexample found (${effCcVerdict || "EQ_EXEC"}); generation time excludes execution testing`,
        sortGroup: lassoCcIsNeq ? 0 : 1,
      },
    ];

    let totalTracked = 0;
    let finishedTracked = 0;

    ER_BASELINE_SPECS.forEach((spec) => {
      const rec = baselineTimings[spec.id];
      if (!rec) {
        if (baselinesRunning) {
          totalTracked += 1;
          entries.push({
            id: spec.id,
            label: spec.label,
            fillColor: "#e2e8f0",
            borderColor: "#94a3b8",
            accentColor: null,
            isMuted: false,
            status: "running",
            isNeq: false,
            verdict: null,
            timeSec: null,
            displayLabel: "",
            badge: makeVerdictBadge(false, null, "running"),
            note: null,
            sortGroup: 2,
          });
        }
        return;
      }

      if (rec.status === "skipped") {
        return;
      }

      totalTracked += 1;
      if (rec.status !== "running" && rec.status !== "queued") finishedTracked += 1;

      if (rec.status === "completed" && rec.time_sec !== null && rec.time_sec !== undefined) {
        const secVal = Number(rec.time_sec);
        const confirmedNeq = Boolean(rec.is_neq || String(rec.verdict || "").startsWith("NEQ"));
        const vStr = rec.verdict || (confirmedNeq ? "NEQ" : "EQ_EXEC");
        entries.push({
          id: spec.id,
          label: spec.label,
          fillColor: spec.color,
          borderColor: spec.color,
          accentColor: spec.color,
          isMuted: !confirmedNeq,
          status: "completed",
          isNeq: confirmedNeq,
          verdict: vStr,
          timeSec: secVal,
          displayLabel: formatToolSeconds(secVal),
          badge: makeVerdictBadge(confirmedNeq, vStr, "completed"),
          note: confirmedNeq
            ? "Confirmed NEQ via SQLite execution testing (time excludes execution testing)"
            : `No counterexample found (execution test status: ${vStr})`,
          sortGroup: confirmedNeq ? 0 : 1,
        });
      } else if (rec.status === "running" || rec.status === "queued") {
        const isQueued = rec.status === "queued";
        entries.push({
          id: spec.id,
          label: spec.label,
          fillColor: "#e2e8f0",
          borderColor: "#94a3b8",
          accentColor: null,
          isMuted: isQueued,
          status: rec.status,
          isNeq: false,
          verdict: null,
          timeSec: null,
          displayLabel: "",
          badge: makeVerdictBadge(false, null, rec.status),
          note: isQueued ? "Waiting for its turn (tools run one at a time)" : null,
          sortGroup: 2,
        });
      } else if (rec.status === "timeout") {
        const tSec = Number(rec.time_sec || 30.0);
        entries.push({
          id: spec.id,
          label: spec.label,
          fillColor: "#94a3b8",
          borderColor: "#94a3b8",
          accentColor: null,
          isMuted: true,
          status: "timeout",
          isNeq: false,
          verdict: "TIMEOUT",
          timeSec: tSec,
          displayLabel: `${tSec.toFixed(1)}s`,
          badge: makeVerdictBadge(false, "TIMEOUT", "timeout"),
          note: rec.reason || "Timed out",
          sortGroup: 3,
        });
      } else {
        entries.push({
          id: spec.id,
          label: spec.label,
          fillColor: "#f1f5f9",
          borderColor: "#cbd5e1",
          accentColor: null,
          isMuted: true,
          status: "error",
          isNeq: false,
          verdict: "TOOL_ERROR",
          timeSec: null,
          displayLabel: "",
          badge: makeVerdictBadge(false, "TOOL_ERROR", "error"),
          note: rec.reason || "Execution error",
          sortGroup: 4,
        });
      }
    });

    entries.sort((a, b) => {
      if (a.sortGroup !== b.sortGroup) return a.sortGroup - b.sortGroup;
      if (a.timeSec !== null && b.timeSec !== null) return a.timeSec - b.timeSec;
      return 0;
    });

    const confirmedNeqCount = entries.filter((x) => x.isNeq).length;
    const attemptedCount = entries.filter((x) => ["completed", "timeout", "error"].includes(x.status)).length;

    const chartHeight = 345;
    const plottedValues = entries.map((item) => (item.timeSec === null ? 0 : item.timeSec));

    return e(
      "div",
      {
        className: "er-timing-chart-card",
        style: { maxWidth: 585, marginLeft: "auto", marginRight: "auto" },
      },
      e(
        "div",
        { className: "er-timing-chart-header" },
        e(
          "div",
          null,
          e(
            "div",
            { style: { display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" } },
            e(
              "span",
              { style: { fontWeight: 700, fontSize: "13.5px", color: "#0f172a" } },
              "Tool Generation / Solver Time (s, Lower is Faster)"
            ),
            e(
              Tag,
              {
                color: confirmedNeqCount > 0 ? "#15803d" : "default",
                style: { margin: 0, fontWeight: 700, fontSize: "11px", lineHeight: "18px", padding: "0 6px" },
              },
              `\u2713 ${confirmedNeqCount}/${attemptedCount} attempted runs confirmed NEQ`
            )
          )
        ),
        e(
          Space,
          { size: 8, wrap: true },
          baselinesRunning
            ? e(
                "span",
                { className: "er-timing-running-pill" },
                e("span", { className: "er-timing-spinner" }),
                `Running baselines (${finishedTracked}/${totalTracked})...`
              )
            : null
        )
      ),
      e(BarChartCanvas, {
        labels: entries.map((d) => d.label),
        values: plottedValues,
        displayLabels: entries.map((d) => d.displayLabel),
        statusBadges: entries.map((d) => d.badge),
        tooltipNotes: entries.map((d) => d.note),
        mutedFlags: entries.map((d) => Boolean(d.isMuted)),
        accentColors: entries.map((d) => d.accentColor || null),
        colors: entries.map((d) => d.fillColor),
        borderColors: entries.map((d) => d.borderColor),
        horizontal: false,
        compact: true,
        height: chartHeight,
      })
    );
  }

  const XDATA_UNIVERSITY_SCHEMA = `CREATE TABLE classroom (building TEXT(15), room_number TEXT(7), capacity REAL(4, 0), PRIMARY KEY (building, room_number));

CREATE TABLE department (dept_name TEXT(20) PRIMARY KEY, building TEXT(15), budget REAL(12, 2) CHECK (budget > 0));

CREATE TABLE course (course_id TEXT(8) PRIMARY KEY, title TEXT(50), dept_name TEXT(20), credits REAL(2, 0) CHECK (credits > 0), FOREIGN KEY (dept_name) REFERENCES department (dept_name) ON delete SET NULL);

CREATE TABLE instructor (ID TEXT(5) PRIMARY KEY, name TEXT(20) NOT NULL, dept_name TEXT(20), salary REAL(8, 2) CHECK (salary > 29000), FOREIGN KEY (dept_name) REFERENCES department (dept_name) ON delete SET NULL);

CREATE TABLE section (course_id TEXT(8), sec_id TEXT(8), semester TEXT(6) CHECK (semester IN ('Fall', 'Winter', 'Spring', 'Summer')), year REAL(4, 0) CHECK (year > 1701 AND year < 2100), building TEXT(15), room_number TEXT(7), time_slot_id TEXT(4), PRIMARY KEY (course_id, sec_id, semester, year), FOREIGN KEY (course_id) REFERENCES course (course_id) ON delete CASCADE, FOREIGN KEY (building, room_number) REFERENCES classroom (building, room_number) ON delete SET NULL);

CREATE TABLE teaches (ID TEXT(5), course_id TEXT(8), sec_id TEXT(8), semester TEXT(6), year REAL(4, 0), PRIMARY KEY (ID, course_id, sec_id, semester, year), FOREIGN KEY (course_id, sec_id, semester, year) REFERENCES section (course_id, sec_id, semester, year) ON delete CASCADE, FOREIGN KEY (ID) REFERENCES instructor (ID) ON delete CASCADE);

CREATE TABLE student (ID TEXT(5) PRIMARY KEY, name TEXT(20) NOT NULL, dept_name TEXT(20), tot_cred REAL(3, 0) CHECK (tot_cred >= 0), FOREIGN KEY (dept_name) REFERENCES department (dept_name) ON delete SET NULL);

CREATE TABLE takes (ID TEXT(5), course_id TEXT(8), sec_id TEXT(8), semester TEXT(6), year REAL(4, 0), grade TEXT(2), PRIMARY KEY (ID, course_id, sec_id, semester, year), FOREIGN KEY (course_id, sec_id, semester, year) REFERENCES section (course_id, sec_id, semester, year) ON delete CASCADE, FOREIGN KEY (ID) REFERENCES student (ID) ON delete CASCADE);

CREATE TABLE advisor (s_ID TEXT(5) PRIMARY KEY, i_ID TEXT(5), FOREIGN KEY (i_ID) REFERENCES instructor (ID) ON delete SET NULL, FOREIGN KEY (s_ID) REFERENCES student (ID) ON delete CASCADE);

CREATE TABLE time_slot (time_slot_id TEXT(4), day TEXT(1), start_hr REAL(2) CHECK (start_hr >= 0 AND start_hr < 24), start_min REAL(2) CHECK (start_min >= 0 AND start_min < 60), end_hr REAL(2) CHECK (end_hr >= 0 AND end_hr < 24), end_min REAL(2) CHECK (end_min >= 0 AND end_min < 60), PRIMARY KEY (time_slot_id, day, start_hr, start_min));

CREATE TABLE prereq (course_id TEXT(8), prereq_id TEXT(8), PRIMARY KEY (course_id, prereq_id), FOREIGN KEY (course_id) REFERENCES course (course_id) ON delete CASCADE, FOREIGN KEY (prereq_id) REFERENCES course (course_id));

CREATE TABLE grade_value (grade TEXT(2) PRIMARY KEY, value REAL(4, 2));`;

  const SAMPLE_EXAMPLES = [
    {
      key: "xdata_university",
      label: "Example 1: XData University: NOT IN Subquery with NULL (3VL Pitfall)",
      schema: XDATA_UNIVERSITY_SCHEMA,
      gold_sql:
        "SELECT name\nFROM student\nWHERE dept_name NOT IN (SELECT dept_name FROM instructor);",
      prediction_sql:
        "SELECT s.name\nFROM student s\nLEFT JOIN instructor i ON s.dept_name = i.dept_name\nWHERE i.dept_name IS NULL;",
      // Uses the single shared university static database from static_samples.json
      // Static DB: all instructor.dept_name non-NULL, all student.dept_name match → both return 0 rows (MISSED)
      // LASSO generates student with NULL dept_name → Gold returns 0, Pred returns 1 (NEQ)
    },
    {
      key: "join_mismatch",
      label: "Example 2: Join Type Mismatch (LEFT JOIN vs. INNER JOIN)",
      schema:
        "CREATE TABLE departments (\n  dept_id INT PRIMARY KEY,\n  dept_name VARCHAR(50) NOT NULL\n);\n\nCREATE TABLE employees (\n  emp_id INT PRIMARY KEY,\n  emp_name VARCHAR(50) NOT NULL,\n  dept_id INT,\n  salary INT,\n  FOREIGN KEY (dept_id) REFERENCES departments(dept_id)\n);",
      gold_sql:
        "SELECT d.dept_name, COUNT(e.emp_id) AS emp_count\nFROM departments d\nLEFT JOIN employees e ON d.dept_id = e.dept_id\nGROUP BY d.dept_id, d.dept_name;",
      prediction_sql:
        "SELECT d.dept_name, COUNT(e.emp_id) AS emp_count\nFROM departments d\nINNER JOIN employees e ON d.dept_id = e.dept_id\nGROUP BY d.dept_id, d.dept_name;",
    },
    {
      key: "agg_null",
      label: "Example 3: Aggregate NULL Handling (COUNT(*) vs. COUNT(bonus))",
      schema:
        "CREATE TABLE staff (\n  id INT PRIMARY KEY,\n  department VARCHAR(40) NOT NULL,\n  salary INT NOT NULL,\n  bonus INT NULL\n);",
      gold_sql:
        "SELECT department, COUNT(*) AS total_staff, AVG(bonus) AS avg_bonus\nFROM staff\nGROUP BY department;",
      prediction_sql:
        "SELECT department, COUNT(bonus) AS total_staff, AVG(bonus) AS avg_bonus\nFROM staff\nGROUP BY department;",
    },
    {
      key: "null_in_subquery",
      label: "Example 4: NOT IN Subquery with Nullable Column (3VL Pitfall)",
      schema:
        "CREATE TABLE students (\n  student_id INT PRIMARY KEY,\n  student_name VARCHAR(50) NOT NULL\n);\n\nCREATE TABLE exam_submissions (\n  sub_id INT PRIMARY KEY,\n  student_id INT NULL,\n  score INT\n);",
      gold_sql:
        "SELECT s.student_name\nFROM students s\nLEFT JOIN exam_submissions e ON s.student_id = e.student_id\nWHERE e.student_id IS NULL;",
      prediction_sql:
        "SELECT student_name\nFROM students\nWHERE student_id NOT IN (SELECT student_id FROM exam_submissions);",
    },
    {
      key: "boundary_having",
      label: "Example 5: Comparison & HAVING Boundary (>= vs. >)",
      schema:
        "CREATE TABLE orders (\n  order_id INT PRIMARY KEY,\n  customer_id INT NOT NULL,\n  amount INT NOT NULL,\n  status VARCHAR(20) NOT NULL\n);",
      gold_sql:
        "SELECT customer_id, SUM(amount) AS total_spent\nFROM orders\nWHERE status = 'COMPLETED' AND amount >= 100\nGROUP BY customer_id\nHAVING COUNT(*) >= 2;",
      prediction_sql:
        "SELECT customer_id, SUM(amount) AS total_spent\nFROM orders\nWHERE status = 'COMPLETED' AND amount > 100\nGROUP BY customer_id\nHAVING COUNT(*) > 2;",
    },
    {
      key: "anti_join_duplicates",
      label: "Example 6: Anti-Join Row Explosion (NOT EXISTS vs LEFT JOIN)",
      schema: `CREATE TABLE departments (
  dept_id INT PRIMARY KEY,
  dept_name VARCHAR(50) NOT NULL
);

CREATE TABLE employees (
  emp_id INT PRIMARY KEY,
  dept_id INT,
  emp_name VARCHAR(50) NOT NULL,
  salary INT,
  FOREIGN KEY (dept_id) REFERENCES departments(dept_id)
);

CREATE TABLE projects (
  project_id INT PRIMARY KEY,
  dept_id INT,
  project_name VARCHAR(50) NOT NULL,
  budget INT,
  FOREIGN KEY (dept_id) REFERENCES departments(dept_id)
);`,
      gold_sql: `SELECT d.dept_id, d.dept_name
FROM departments d
WHERE NOT EXISTS (
    SELECT 1
    FROM employees e
    WHERE e.dept_id = d.dept_id
      AND e.salary > 120000
)
AND EXISTS (
    SELECT 1
    FROM projects p
    WHERE p.dept_id = d.dept_id
      AND p.budget >= 50000
);`,
      prediction_sql: `SELECT d.dept_id, d.dept_name
FROM departments d
LEFT JOIN employees e
  ON e.dept_id = d.dept_id
 AND e.salary > 120000
LEFT JOIN projects p
  ON p.dept_id = d.dept_id
 AND p.budget >= 50000
WHERE e.emp_id IS NULL
  AND p.project_id IS NOT NULL;`,
    },
    {
      key: "where_vs_having_sum",
      label: "Example 7: WHERE vs HAVING Aggregate Filter (> 1000)",
      schema: `CREATE TABLE customers (
  customer_id INT PRIMARY KEY,
  customer_name VARCHAR(50) NOT NULL,
  region VARCHAR(20)
);

CREATE TABLE sales (
  sale_id INT PRIMARY KEY,
  customer_id INT NOT NULL,
  sale_date DATE,
  amount INT NOT NULL,
  status VARCHAR(20) NOT NULL,
  FOREIGN KEY (customer_id) REFERENCES customers(customer_id)
);`,
      gold_sql: `SELECT c.customer_id, c.customer_name, SUM(s.amount) AS total
FROM customers c
JOIN sales s ON s.customer_id = c.customer_id
WHERE s.status = 'COMPLETED'
GROUP BY c.customer_id, c.customer_name
HAVING SUM(s.amount) > 1000;`,
      prediction_sql: `SELECT c.customer_id, c.customer_name, SUM(s.amount) AS total
FROM customers c
JOIN sales s ON s.customer_id = c.customer_id
WHERE s.status = 'COMPLETED'
  AND s.amount > 1000
GROUP BY c.customer_id, c.customer_name;`,
    },
    {
      key: "window_rank_ties",
      label: "Example 8: Window RANK vs Correlated Count (Salary Ties)",
      schema: `CREATE TABLE employees (
  emp_id INT PRIMARY KEY,
  emp_name VARCHAR(50) NOT NULL,
  dept_id INT,
  salary INT NOT NULL
);`,
      gold_sql: `SELECT emp_id, emp_name, dept_id, salary,
       RANK() OVER (PARTITION BY dept_id ORDER BY salary DESC) AS salary_rank
FROM employees;`,
      prediction_sql: `SELECT e.emp_id, e.emp_name, e.dept_id, e.salary,
       (SELECT COUNT(*) + 1
          FROM employees x
         WHERE x.dept_id = e.dept_id
           AND x.salary > e.salary) AS salary_rank
FROM employees e;`,
    },
    {
      key: "integer_division_join",
      label: "Example 9: Integer Division over Joined Invoices",
      schema: `CREATE TABLE customers (
  customer_id INT PRIMARY KEY,
  customer_name VARCHAR(50) NOT NULL,
  region VARCHAR(20) NOT NULL
);

CREATE TABLE invoices (
  invoice_id INT PRIMARY KEY,
  customer_id INT NOT NULL,
  subtotal INT NOT NULL,
  tax INT NOT NULL,
  discount INT NOT NULL,
  status VARCHAR(20) NOT NULL,
  FOREIGN KEY (customer_id) REFERENCES customers(customer_id)
);`,
      gold_sql: `SELECT c.customer_id, c.customer_name,
       SUM((i.subtotal + i.tax - i.discount) / 12) AS monthly_net
FROM customers c
JOIN invoices i ON i.customer_id = c.customer_id
WHERE i.status = 'PAID'
GROUP BY c.customer_id, c.customer_name;`,
      prediction_sql: `SELECT c.customer_id, c.customer_name,
       SUM(i.subtotal / 12 + i.tax / 12 - i.discount / 12) AS monthly_net
FROM customers c
JOIN invoices i ON i.customer_id = c.customer_id
WHERE i.status = 'PAID'
GROUP BY c.customer_id, c.customer_name;`,
    },
  ];

  const SQL_TOKEN_REGEX =
    /(--[^\n]*|\/\*[\s\S]*?\*\/|'(?:''|[^'])*'|\b(?:WITH|RECURSIVE|SELECT|FROM|WHERE|JOIN|INNER|LEFT|RIGHT|FULL|OUTER|CROSS|ON|GROUP|BY|ORDER|HAVING|LIMIT|OFFSET|FETCH|TIES|ONLY|DISTINCT|AS|AND|OR|NOT|IN|EXISTS|IS|NULL|CREATE|TABLE|PRIMARY|KEY|FOREIGN|REFERENCES|INSERT|INTO|VALUES|CASE|WHEN|THEN|ELSE|END|UNION|ALL|INTERSECT|EXCEPT|ASC|DESC|NULLS|LAST|FIRST|BETWEEN|LIKE|CAST|OVER|PARTITION|FILTER|PRAGMA|CHECK|UNIQUE|DEFAULT|INT|INTEGER|TEXT|VARCHAR|REAL|FLOAT|NUMERIC|DATE|TIMESTAMP|BOOLEAN)\b|\b(?:COUNT|SUM|AVG|MIN|MAX|COALESCE|IFNULL|NULLIF|ROUND|ABS|UPPER|LOWER|LENGTH|SUBSTR|STRFTIME|EXTRACT|RANK|DENSE_RANK|ROW_NUMBER|ARRAY_AGG)\b|\b\d+(?:\.\d+)?\b)/gi;

  const SQL_KW_SET = new Set([
    "WITH", "RECURSIVE", "SELECT", "FROM", "WHERE", "JOIN", "INNER", "LEFT", "RIGHT", "FULL", "OUTER", "CROSS",
    "ON", "GROUP", "BY", "ORDER", "HAVING", "LIMIT", "OFFSET", "FETCH", "TIES", "ONLY", "DISTINCT", "AS", "AND",
    "OR", "NOT", "IN", "EXISTS", "IS", "NULL", "CREATE", "TABLE", "PRIMARY", "KEY",
    "FOREIGN", "REFERENCES", "INSERT", "INTO", "VALUES", "CASE", "WHEN", "THEN", "ELSE",
    "END", "UNION", "ALL", "INTERSECT", "EXCEPT", "ASC", "DESC", "NULLS", "LAST", "FIRST",
    "BETWEEN", "LIKE", "CAST", "OVER", "PARTITION", "FILTER", "PRAGMA", "CHECK", "UNIQUE", "DEFAULT", "INT", "INTEGER",
    "TEXT", "VARCHAR", "REAL", "FLOAT", "NUMERIC", "DATE", "TIMESTAMP", "BOOLEAN",
  ]);

  function tokenizeSqlNodes(rawText, preserveCase = false) {
    if (!rawText) return null;
    const parts = String(rawText).split(SQL_TOKEN_REGEX);
    return parts.map((part, idx) => {
      if (!part) return null;
      if (part.startsWith("--") || part.startsWith("/*")) {
        return e("span", { key: idx, className: "sql-cmt" }, part);
      }
      if (part.startsWith("'")) {
        return e("span", { key: idx, className: "sql-str" }, part);
      }
      if (/^\d+(?:\.\d+)?$/.test(part)) {
        return e("span", { key: idx, className: "sql-num" }, part);
      }
      const up = part.toUpperCase();
      if (SQL_KW_SET.has(up)) {
        return e("span", { key: idx, className: "sql-kw" }, preserveCase ? part : up);
      }
      if (/^(COUNT|SUM|AVG|MIN|MAX|COALESCE|IFNULL|NULLIF|ROUND|ABS|UPPER|LOWER|LENGTH|SUBSTR|STRFTIME|EXTRACT|RANK|DENSE_RANK|ROW_NUMBER|ARRAY_AGG)$/i.test(part)) {
        return e("span", { key: idx, className: "sql-fn" }, preserveCase ? part : up);
      }
      return part;
    });
  }

  // Live Syntax-Highlighted SQL Input Textbox Component
  function SqlCodeEditor({ value, onChange, rows = 5, maxHeight = null, placeholder = "", hasError = false, textareaRef = null }) {
    const preRef = useRef(null);
    const minH = Math.max(rows * 22 + 24, 96);

    const handleScroll = (ev) => {
      if (preRef.current) {
        preRef.current.scrollTop = ev.target.scrollTop;
        preRef.current.scrollLeft = ev.target.scrollLeft;
      }
    };

    const textVal = value || "";
    const displayNodes = textVal
      ? tokenizeSqlNodes(textVal + (textVal.endsWith("\n") ? " " : ""), true)
      : e("span", { style: { color: "#94a3b8" } }, placeholder);

    const wrapStyle = { minHeight: minH };
    const preStyle = { minHeight: minH };
    if (maxHeight) {
      wrapStyle.maxHeight = maxHeight;
      preStyle.maxHeight = maxHeight;
      preStyle.overflow = "hidden";
    }

    return e(
      "div",
      { className: `sql-editor-wrap ${hasError ? "has-sql-error" : ""}`, style: wrapStyle },
      e(
        "pre",
        {
          ref: preRef,
          className: "sql-editor-highlight",
          "aria-hidden": "true",
          style: preStyle,
        },
        displayNodes
      ),
      e("textarea", {
        ref: textareaRef,
        className: "sql-editor-textarea",
        value: textVal,
        onChange: (ev) => onChange(ev.target.value),
        onScroll: handleScroll,
        spellCheck: false,
        autoCapitalize: "off",
        autoComplete: "off",
        autoCorrect: "off",
        placeholder: "",
      })
    );
  }

  function cleanIdentName(raw) {
    const seg = String(raw || "").trim().split(".").pop() || "";
    return seg.replace(/^["`\[]+|["`\]]+$/g, "");
  }

  function splitTopLevelSqlItems(body) {
    const items = [];
    let cur = "";
    let depth = 0;
    let inStr = false;
    for (let i = 0; i < body.length; i++) {
      const ch = body[i];
      if (ch === "'" && body[i - 1] !== "\\") {
        inStr = !inStr;
        cur += ch;
      } else if (!inStr) {
        if (ch === "(") depth++;
        else if (ch === ")" && depth > 0) depth--;
        if (ch === "," && depth === 0) {
          if (cur.trim()) items.push(cur.trim());
          cur = "";
          continue;
        }
        cur += ch;
      } else {
        cur += ch;
      }
    }
    if (cur.trim()) items.push(cur.trim());
    return items;
  }

  function parseDdlForErDiagram(ddlText) {
    const cleanSql = String(ddlText || "")
      .replace(/--[^\n]*/g, "")
      .replace(/\/\*[\s\S]*?\*\//g, "");

    const tablesByName = {};
    const tableOrder = [];
    const relations = [];

    const createRe = /\bCREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([^\s(]+)\s*\(/gi;
    let m;
    while ((m = createRe.exec(cleanSql)) !== null) {
      const tName = cleanIdentName(m[1]);
      let idx = createRe.lastIndex;
      let depth = 1;
      let inStr = false;
      const startIdx = idx;
      while (idx < cleanSql.length && depth > 0) {
        const ch = cleanSql[idx];
        if (ch === "'" && cleanSql[idx - 1] !== "\\") inStr = !inStr;
        else if (!inStr) {
          if (ch === "(") depth++;
          else if (ch === ")") depth--;
        }
        idx++;
      }
      const body = cleanSql.slice(startIdx, Math.max(startIdx, idx - 1));
      const tbl = {
        name: tName,
        columns: [],
        pkCols: new Set(),
        fkCols: {},
      };
      tablesByName[tName.toLowerCase()] = tbl;
      tableOrder.push(tbl);

      const parts = splitTopLevelSqlItems(body);
      parts.forEach((part) => {
        const trimmed = part.trim();
        const pkMatch = trimmed.match(/^(?:CONSTRAINT\s+\S+\s+)?PRIMARY\s+KEY\s*\(([^)]+)\)/i);
        if (pkMatch) {
          pkMatch[1].split(",").forEach((c) => tbl.pkCols.add(cleanIdentName(c).toLowerCase()));
          return;
        }
        const fkMatch = trimmed.match(
          /^(?:CONSTRAINT\s+\S+\s+)?FOREIGN\s+KEY\s*\(([^)]+)\)\s+REFERENCES\s+([^\s(]+)\s*\(([^)]+)\)/i
        );
        if (fkMatch) {
          const fromCols = fkMatch[1].split(",").map((c) => cleanIdentName(c));
          const toTable = cleanIdentName(fkMatch[2]);
          const toCols = fkMatch[3].split(",").map((c) => cleanIdentName(c));
          fromCols.forEach((fc, fIdx) => {
            tbl.fkCols[fc.toLowerCase()] = `${toTable}.${toCols[fIdx] || toCols[0] || ""}`;
          });
          relations.push({
            fromTable: tName,
            toTable,
            fromCols,
            toCols,
          });
          return;
        }
        if (/^(?:CONSTRAINT|UNIQUE|CHECK|EXCLUDE|INDEX|KEY)\b/i.test(trimmed)) {
          return;
        }
        const colHead = trimmed.match(/^([^\s]+)\s+([\s\S]+)$/);
        if (!colHead) return;
        const colName = cleanIdentName(colHead[1]);
        let rest = colHead[2].trim();
        const inlinePk = /\bPRIMARY\s+KEY\b/i.test(rest);
        const notNull = /\bNOT\s+NULL\b/i.test(rest);
        const inlineRef = rest.match(/\bREFERENCES\s+([^\s(]+)\s*(?:\(([^)]+)\))?/i);
        if (inlinePk) tbl.pkCols.add(colName.toLowerCase());
        if (inlineRef) {
          const refTbl = cleanIdentName(inlineRef[1]);
          const refCol = cleanIdentName(inlineRef[2] || colName);
          tbl.fkCols[colName.toLowerCase()] = `${refTbl}.${refCol}`;
          relations.push({ fromTable: tName, toTable: refTbl, fromCols: [colName], toCols: [refCol] });
        }
        const typeOnly = rest
          .replace(/\b(?:NOT\s+NULL|NULL|PRIMARY\s+KEY|UNIQUE|REFERENCES\b[\s\S]*|CHECK\b[\s\S]*|DEFAULT\b[\s\S]*|CONSTRAINT\b[\s\S]*)$/i, "")
          .trim()
          .replace(/\s+/g, " ");
        tbl.columns.push({
          name: colName,
          type: (typeOnly || "TEXT").slice(0, 22),
          notNull: notNull || inlinePk,
        });
      });
    }

    const alterFkRe = /\bALTER\s+TABLE\s+(?:ONLY\s+)?([^\s]+)\s+ADD\s+(?:CONSTRAINT\s+\S+\s+)?FOREIGN\s+KEY\s*\(([^)]+)\)\s+REFERENCES\s+([^\s(]+)\s*\(([^)]+)\)/gi;
    let am;
    while ((am = alterFkRe.exec(cleanSql)) !== null) {
      const fromT = cleanIdentName(am[1]);
      const tbl = tablesByName[fromT.toLowerCase()];
      const fromCols = am[2].split(",").map((c) => cleanIdentName(c));
      const toT = cleanIdentName(am[3]);
      const toCols = am[4].split(",").map((c) => cleanIdentName(c));
      if (tbl) {
        fromCols.forEach((fc, idx) => {
          tbl.fkCols[fc.toLowerCase()] = `${toT}.${toCols[idx] || toCols[0] || ""}`;
        });
      }
      relations.push({ fromTable: fromT, toTable: toT, fromCols, toCols });
    }

    // Order tables cleanly so parent reference tables appear earlier than child tables
    const outDegree = {};
    relations.forEach((r) => {
      const k = r.fromTable.toLowerCase();
      if (r.toTable.toLowerCase() !== k) outDegree[k] = (outDegree[k] || 0) + 1;
    });
    const orderedTables = [...tableOrder].sort((a, b) => {
      const da = outDegree[a.name.toLowerCase()] || 0;
      const db = outDegree[b.name.toLowerCase()] || 0;
      if (da !== db) return da - db;
      return a.name.localeCompare(b.name);
    });

    return { tables: orderedTables, relations };
  }

  function SchemaErDiagram({ ddlText, loading = false }) {
    const viewportRef = useRef(null);
    const stageRef = useRef(null);
    const dragRef = useRef({ active: false, startX: 0, startY: 0, origX: 0, origY: 0 });

    const [hoveredTable, setHoveredTable] = useState(null);
    const [svgSize, setSvgSize] = useState({ w: 1160, h: 640 });
    const [edgePaths, setEdgePaths] = useState([]);
    const [zoom, setZoom] = useState(0.75);
    const [pan, setPan] = useState({ x: 16, y: 12 });
    const [dragging, setDragging] = useState(false);
    const [expanded, setExpanded] = useState(false);

    const parsed = React.useMemo(() => parseDdlForErDiagram(ddlText), [ddlText]);

    const measureAndFit = (shouldFit = false) => {
      const vp = viewportRef.current;
      const stage = stageRef.current;
      if (!vp || !stage || !parsed.tables.length) {
        setEdgePaths([]);
        return;
      }

      const nodeRects = {};
      stage.querySelectorAll("[data-er-node]").forEach((el) => {
        const name = el.getAttribute("data-er-node");
        const left = el.offsetLeft;
        const top = el.offsetTop;
        const w = el.offsetWidth;
        const h = el.offsetHeight;
        nodeRects[name.toLowerCase()] = {
          cx: left + w / 2,
          cy: top + h / 2,
          left,
          right: left + w,
          top,
          bottom: top + h,
        };
      });

      const paths = [];
      parsed.relations.forEach((rel, idx) => {
        const a = nodeRects[rel.fromTable.toLowerCase()];
        const b = nodeRects[rel.toTable.toLowerCase()];
        if (!a || !b) return;
        if (rel.fromTable.toLowerCase() === rel.toTable.toLowerCase()) {
          const x = a.right;
          const y = a.top + 22;
          paths.push({
            key: `rel-${idx}`,
            from: rel.fromTable,
            to: rel.toTable,
            d: `M ${x} ${y} C ${x + 30} ${y - 20}, ${x + 30} ${y + 24}, ${x} ${y + 12}`,
            x1: x,
            y1: y,
            x2: x,
            y2: y + 12,
          });
          return;
        }
        const horizDiff = Math.abs(b.cx - a.cx);
        const vertDiff = Math.abs(b.cy - a.cy);
        let x1, y1, x2, y2, d;
        if (horizDiff >= vertDiff) {
          x1 = b.cx >= a.cx ? a.right : a.left;
          y1 = a.cy;
          x2 = b.cx >= a.cx ? b.left : b.right;
          y2 = b.cy;
          const mx = (x1 + x2) / 2;
          d = `M ${x1} ${y1} C ${mx} ${y1}, ${mx} ${y2}, ${x2} ${y2}`;
        } else {
          x1 = a.cx;
          y1 = b.cy >= a.cy ? a.bottom : a.top;
          x2 = b.cx;
          y2 = b.cy >= a.cy ? b.top : b.bottom;
          const my = (y1 + y2) / 2;
          d = `M ${x1} ${y1} C ${x1} ${my}, ${x2} ${my}, ${x2} ${y2}`;
        }
        paths.push({
          key: `rel-${idx}`,
          from: rel.fromTable,
          to: rel.toTable,
          d,
          x1,
          y1,
          x2,
          y2,
        });
      });

      const stageW = Math.max(stage.scrollWidth, 1160);
      const stageH = Math.max(stage.scrollHeight, 420);
      setSvgSize({ w: stageW, h: stageH });
      setEdgePaths(paths);

      if (shouldFit) {
        const vw = Math.max(vp.clientWidth - 20, 240);
        const vh = Math.max(vp.clientHeight - 20, 200);
        const fitZoom = Math.max(0.32, Math.min(1.0, Math.min(vw / stageW, vh / stageH)));
        const centeredX = Math.max(8, Math.round((vp.clientWidth - stageW * fitZoom) / 2));
        const centeredY = Math.max(8, Math.round((vp.clientHeight - stageH * fitZoom) / 2));
        setZoom(fitZoom);
        setPan({ x: centeredX, y: centeredY });
      }
    };

    useLayoutEffect(() => {
      measureAndFit(true);
      const vp = viewportRef.current;
      if (!vp) return;
      let ro = null;
      if (typeof ResizeObserver !== "undefined") {
        ro = new ResizeObserver(() => measureAndFit(false));
        ro.observe(vp);
      }
      const handleWinResize = () => measureAndFit(true);
      window.addEventListener("resize", handleWinResize);
      return () => {
        if (ro) ro.disconnect();
        window.removeEventListener("resize", handleWinResize);
      };
    }, [ddlText, expanded, parsed.tables.length, parsed.relations.length]);

    useEffect(() => {
      if (!expanded) return;
      const onKey = (ev) => {
        if (ev.key === "Escape") setExpanded(false);
      };
      window.addEventListener("keydown", onKey);
      return () => window.removeEventListener("keydown", onKey);
    }, [expanded]);

    const applyZoom = (nextZoom, anchorClientX = null, anchorClientY = null) => {
      const clamped = Math.max(0.28, Math.min(2.2, Number(nextZoom.toFixed(2))));
      const vp = viewportRef.current;
      if (vp && anchorClientX !== null && anchorClientY !== null) {
        const rect = vp.getBoundingClientRect();
        const vx = anchorClientX - rect.left;
        const vy = anchorClientY - rect.top;
        const sx = (vx - pan.x) / zoom;
        const sy = (vy - pan.y) / zoom;
        setPan({ x: Math.round(vx - sx * clamped), y: Math.round(vy - sy * clamped) });
      }
      setZoom(clamped);
    };

    const handleMouseDown = (ev) => {
      if (ev.button !== 0) return;
      dragRef.current = {
        active: true,
        startX: ev.clientX,
        startY: ev.clientY,
        origX: pan.x,
        origY: pan.y,
      };
      setDragging(true);
    };

    const handleMouseMove = (ev) => {
      if (!dragRef.current.active) return;
      setPan({
        x: dragRef.current.origX + (ev.clientX - dragRef.current.startX),
        y: dragRef.current.origY + (ev.clientY - dragRef.current.startY),
      });
    };

    const stopDragging = () => {
      if (dragRef.current.active) {
        dragRef.current.active = false;
        setDragging(false);
      }
    };

    const handleWheel = (ev) => {
      if (!expanded && !ev.ctrlKey && !ev.metaKey) return;
      ev.preventDefault();
      const delta = ev.deltaY < 0 ? 0.12 : -0.12;
      applyZoom(zoom + delta, ev.clientX, ev.clientY);
    };

    if (!ddlText || !ddlText.trim()) {
      return e(
        "div",
        { className: "er-diagram-shell", style: { padding: "14px 16px", color: "#64748b", fontSize: "13px" } },
        loading ? "Loading schema ER diagram..." : "Enter or select a CREATE TABLE schema to render its ER diagram."
      );
    }

    if (parsed.tables.length === 0) {
      return e(
        "div",
        { className: "er-diagram-shell", style: { padding: "14px 16px", color: "#64748b", fontSize: "13px" } },
        "No CREATE TABLE definitions detected yet to build an ER diagram."
      );
    }

    const connectedToHovered = new Set();
    if (hoveredTable) {
      const hl = hoveredTable.toLowerCase();
      connectedToHovered.add(hl);
      parsed.relations.forEach((r) => {
        if (r.fromTable.toLowerCase() === hl || r.toTable.toLowerCase() === hl) {
          connectedToHovered.add(r.fromTable.toLowerCase());
          connectedToHovered.add(r.toTable.toLowerCase());
        }
      });
    }

    const diagramShell = e(
      "div",
      { className: `er-diagram-shell ${expanded ? "is-expanded" : ""}` },
      e(
        "div",
        { className: "er-diagram-toolbar" },
        e(
          "div",
          { className: "er-diagram-legend" },
          e("span", { style: { fontWeight: 700, color: "#0f172a" } }, `${parsed.tables.length} Tables`),
          e("span", { style: { color: "#64748b" } }, `${parsed.relations.length} Relations`),
          e(
            "span",
            { style: { display: "inline-flex", alignItems: "center", gap: 4 } },
            e("span", { className: "er-key-badge er-key-pk" }, "PK"),
            "Primary"
          ),
          e(
            "span",
            { style: { display: "inline-flex", alignItems: "center", gap: 4 } },
            e("span", { className: "er-key-badge er-key-fk" }, "FK"),
            "Foreign"
          )
        ),
        e(
          "div",
          { className: "er-zoom-controls" },
          e("span", { style: { color: "#64748b", fontSize: "11.5px", marginRight: 4 } }, "Drag to pan"),
          e(
            "button",
            { type: "button", className: "er-ctrl-btn", onClick: () => applyZoom(zoom - 0.15), title: "Zoom out" },
            "-"
          ),
          e("span", { className: "er-zoom-pct" }, `${Math.round(zoom * 100)}%`),
          e(
            "button",
            { type: "button", className: "er-ctrl-btn", onClick: () => applyZoom(zoom + 0.15), title: "Zoom in" },
            "+"
          ),
          e(
            "button",
            { type: "button", className: "er-ctrl-btn", onClick: () => measureAndFit(true) },
            "Fit All"
          ),
          e(
            "button",
            {
              type: "button",
              className: `er-ctrl-btn ${expanded ? "is-primary" : ""}`,
              onClick: () => setExpanded((v) => !v),
            },
            expanded ? "Close (Esc)" : "Expand"
          )
        )
      ),
      e(
        "div",
        {
          className: `er-diagram-viewport ${dragging ? "is-dragging" : ""}`,
          ref: viewportRef,
          onMouseDown: handleMouseDown,
          onMouseMove: handleMouseMove,
          onMouseUp: stopDragging,
          onMouseLeave: stopDragging,
          onWheel: handleWheel,
        },
        e(
          "div",
          {
            className: "er-stage",
            ref: stageRef,
            style: { transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})` },
          },
          e(
            "svg",
            {
              className: "er-svg-layer",
              width: svgSize.w,
              height: svgSize.h,
              viewBox: `0 0 ${svgSize.w} ${svgSize.h}`,
            },
            edgePaths.map((ep) => {
              const active =
                hoveredTable &&
                (ep.from.toLowerCase() === hoveredTable.toLowerCase() ||
                  ep.to.toLowerCase() === hoveredTable.toLowerCase());
              const dimmed = hoveredTable && !active;
              return e(
                "g",
                { key: ep.key },
                e("path", {
                  d: ep.d,
                  fill: "none",
                  stroke: active ? "#2563eb" : "#64748b",
                  strokeWidth: active ? 2.8 : 1.6,
                  strokeOpacity: dimmed ? 0.16 : active ? 0.98 : 0.6,
                }),
                e("circle", {
                  cx: ep.x1,
                  cy: ep.y1,
                  r: active ? 4.5 : 3.2,
                  fill: active ? "#2563eb" : "#64748b",
                  fillOpacity: dimmed ? 0.2 : 0.9,
                }),
                e("circle", {
                  cx: ep.x2,
                  cy: ep.y2,
                  r: active ? 4.5 : 3.2,
                  fill: "#f59e0b",
                  fillOpacity: dimmed ? 0.2 : 0.95,
                })
              );
            })
          ),
          e(
            "div",
            { className: "er-nodes-grid" },
            parsed.tables.map((tbl) => {
              const tLow = tbl.name.toLowerCase();
              const isHi = hoveredTable && connectedToHovered.has(tLow);
              const isDim = hoveredTable && !isHi;
              return e(
                "div",
                {
                  key: tbl.name,
                  "data-er-node": tbl.name,
                  className: `er-node-card ${isHi ? "is-highlighted" : ""} ${isDim ? "is-dimmed" : ""}`,
                  onMouseEnter: () => setHoveredTable(tbl.name),
                  onMouseLeave: () => setHoveredTable(null),
                },
                e(
                  "div",
                  { className: "er-node-head" },
                  e("span", null, tbl.name),
                  e("span", { style: { fontSize: "10.5px", fontWeight: 500, opacity: 0.78 } }, `${tbl.columns.length} cols`)
                ),
                e(
                  "div",
                  { className: "er-node-cols" },
                  tbl.columns.map((col) => {
                    const cLow = col.name.toLowerCase();
                    const isPk = tbl.pkCols.has(cLow);
                    const fkTarget = tbl.fkCols[cLow];
                    return e(
                      "div",
                      { key: col.name, className: "er-col-row", title: fkTarget ? `FK -> ${fkTarget}` : undefined },
                      e(
                        "div",
                        { className: "er-col-left" },
                        isPk ? e("span", { className: "er-key-badge er-key-pk" }, "PK") : null,
                        fkTarget ? e("span", { className: "er-key-badge er-key-fk" }, "FK") : null,
                        e("span", { className: `er-col-name ${isPk ? "is-pk" : ""}` }, col.name)
                      ),
                      e("span", { className: "er-col-type" }, col.type + (col.notNull ? "" : "?"))
                    );
                  })
                )
              );
            })
          )
        )
      )
    );

    if (expanded) {
      return e(
        React.Fragment,
        null,
        e("div", { className: "er-expanded-backdrop", onClick: () => setExpanded(false) }),
        diagramShell
      );
    }
    return diagramShell;
  }

  function formatSqlText(sql) {
    if (!sql) return "";
    let s = String(sql).trim();
    if (!s.includes("\n") && s.length > 75 && !s.toUpperCase().startsWith("INSERT")) {
      s = s.replace(
        /\b(FROM|LEFT\s+OUTER\s+JOIN|RIGHT\s+OUTER\s+JOIN|FULL\s+OUTER\s+JOIN|LEFT\s+JOIN|RIGHT\s+JOIN|INNER\s+JOIN|CROSS\s+JOIN|JOIN|WHERE|GROUP\s+BY|HAVING|ORDER\s+BY|LIMIT|UNION\s+ALL|UNION|INTERSECT|EXCEPT)\b/gi,
        "\n$1"
      );
    }
    return s;
  }

  function renderHighlightedSql(sqlText) {
    if (!sqlText) return null;
    const formatted = formatSqlText(sqlText);
    return e("pre", { className: "sql-highlighted-block" }, tokenizeSqlNodes(formatted, false));
  }

  function RelationalGrid({ title, columns = [], rows = [], error = null, emptyText = "0 rows (Empty Result)", variant = "default" }) {
    if (error) {
      return e(Alert, {
        type: "warning",
        showIcon: true,
        message: title || "Query Execution Notice",
        description: error,
      });
    }
    if (!columns || columns.length === 0) {
      return e(
        "div",
        {
          className: `rgrid-card rgrid-${variant}`,
          style: {
            padding: "8px 12px",
            textAlign: "center",
          },
        },
        title ? e("div", { style: { fontWeight: 700, marginBottom: 4, fontSize: "13px" } }, title) : null,
        e("span", { className: "code-font", style: { fontSize: "12px" } }, emptyText)
      );
    }

    const antCols = columns.map((colName, cIdx) => ({
      title: colName,
      dataIndex: String(cIdx),
      key: String(cIdx),
      align: "center",
      render: (val) =>
        val === null || val === undefined
          ? e(Tag, { className: "code-font", style: { fontSize: "11px", color: "#64748b", margin: 0 } }, "NULL")
          : e("span", { style: { fontSize: "13px" } }, String(val)),
    }));

    const dataSource = rows.map((r, rIdx) => {
      const obj = { key: String(rIdx) };
      columns.forEach((_, cIdx) => {
        obj[String(cIdx)] = r[cIdx];
      });
      return obj;
    });

    return e(
      "div",
      { className: `rgrid-card rgrid-${variant}` },
      title
        ? e(
            "div",
            { className: "rgrid-card-head" },
            e("span", null, title),
            e("span", { style: { opacity: 0.75, fontWeight: 600, fontSize: "12px" } }, `${rows.length} row(s)`)
          )
        : null,
      e(Table, {
        columns: antCols,
        dataSource,
        size: "small",
        pagination: rows.length > 6 ? { pageSize: 6, size: "small" } : false,
        scroll: { x: "max-content" },
        locale: { emptyText },
      })
    );
  }

  function DatasetCard({ ds, mode }) {
    const tableCount = (ds.tables || []).length;

    return e(
      "div",
      {
        style: {
          border: "1px solid #cbd5e1",
          borderRadius: 6,
          padding: "14px 16px",
          background: "#ffffff",
          marginBottom: "12px",
        },
      },
      e(
        "div",
        {
          style: {
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            flexWrap: "wrap",
            gap: 10,
            marginBottom: 8,
          },
        },
        e(
          Space,
          { size: 8, wrap: true },
          e(
            Tag,
            { color: "#1d4ed8", style: { fontWeight: 700, fontSize: "12px" } },
            `Dataset #${ds.dataset_idx}`
          ),
          e(
            "span",
            { className: "code-font", style: { fontWeight: 700, fontSize: "13px", color: "#0f172a" } },
            ds.strategy
          ),
          e(Tag, { color: ds.source === "pred" ? "purple" : "geekblue", style: { fontWeight: 700 } }, ds.source || "gold"),
          e(Tag, null, `${ds.total_rows} row(s)`)
        )
      ),

      ds.description
        ? e(
            "div",
            { style: { marginBottom: 8, color: "#475569", fontSize: "13px" } },
            e("strong", { style: { color: "#0f172a" } }, "Target: "),
            ds.description
          )
        : null,

      renderHighlightedSql(ds.insert_sql || "-- Empty dataset (0 rows across all tables)"),

      // Collapse component for showing/hiding populated tables and query outputs
      e(
        "div",
        { style: { marginTop: 10 } },
        e(Collapse, {
          size: "small",
          items: [
            {
              key: "tables",
              label: `View in Tables (${tableCount} populated table${tableCount === 1 ? "" : "s"} & query output)`,
              children: e(
                "div",
                null,
                e(
                  "div",
                  { style: { fontWeight: 700, fontSize: "13px", marginBottom: 8, color: "#0f172a" } },
                  "Populated Database Tables:"
                ),
                ds.tables && ds.tables.length > 0
                  ? e(
                      "div",
                      {
                        style: {
                          display: "grid",
                          gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))",
                          gap: 12,
                          marginBottom: 12,
                        },
                      },
                      ds.tables.map((tbl) =>
                        e(RelationalGrid, {
                          key: tbl.table_name,
                          title: `Table: ${tbl.table_name}`,
                          columns: tbl.columns,
                          rows: tbl.rows,
                          variant: "dataset",
                        })
                      )
                    )
                  : e(
                      "div",
                      { style: { padding: "8px 12px", background: "#fffdf5", border: "1px solid #f59e0b", marginBottom: 12 } },
                      "Empty Database Instance (0 rows)"
                    ),
                mode === "er"
                  ? e(
                      "div",
                      { className: "chart-pair-grid" },
                      e(RelationalGrid, {
                        title: "Reference Query Output",
                        columns: ds.gold_result?.columns || [],
                        rows: ds.gold_result?.rows || [],
                        error: ds.gold_result?.error,
                        variant: "expected",
                      }),
                      e(RelationalGrid, {
                        title: "Candidate Query Output",
                        columns: ds.pred_result?.columns || [],
                        rows: ds.pred_result?.rows || [],
                        error: ds.pred_result?.error,
                        variant: ds.kills_mutant ? "actual_diff" : "actual",
                      })
                    )
                  : e(RelationalGrid, {
                      title: "Query Execution Output",
                      columns: ds.gold_result?.columns || [],
                      rows: ds.gold_result?.rows || [],
                      error: ds.gold_result?.error,
                      variant: "expected",
                    })
              ),
            },
          ],
        })
      )
    );
  }

  /* ==========================================================================
     LASSO-Opt Interactive 5-Step Clickable Connected CEGIS Workflow
     ========================================================================== */

  const OPT_TAB_STEPS = [
    { key: "initial_prompt", num: "1", label: "Initial LLM Generation" },
    { key: "data_gen", num: "2", label: "LASSO Test Data Generation" },
    { key: "test", num: "3", label: "Execution Test" },
    { key: "repair", num: "4", label: "Repair" },
    { key: "final", num: "5", label: "Final" },
  ];

  function StatusGlyph({ status }) {
    if (status === "running") {
      return e("span", { className: "wf-spinner", "aria-label": "Running" });
    }
    if (status === "done") {
      return e("span", { className: "wf-badge-icon wf-icon-done" }, "\u2713");
    }
    if (status === "refuted" || status === "error") {
      return e("span", { className: "wf-badge-icon wf-icon-refuted" }, "\u2717");
    }
    if (status === "warning") {
      return e("span", { className: "wf-badge-icon wf-icon-warning" }, "!");
    }
    return e("span", { className: "wf-badge-icon wf-icon-idle" }, "\u2022");
  }

  function formatDurationBadge(ms) {
    if (ms === undefined || ms === null) return null;
    if (ms >= 1000) {
      return `${(ms / 1000).toFixed(2)} s`;
    }
    return `${Number(ms).toFixed(1)} ms`;
  }

  /* ==========================================================================
     Shared Left/Right Attack & Counterexample Inspector (All 3 Modes)
     ========================================================================== */

  function isAttackDiff(ds) {
    if (!ds) return false;
    const st = String(ds.status || "");
    return Boolean(
      ds.kills_mutant ||
        st.startsWith("NEQ") ||
        st === "ERROR_QUERY_EXECUTION" ||
        st === "ERROR_SYNTAX" ||
        st === "ERROR"
    );
  }

  function isAttackSkipped(ds) {
    if (!ds) return false;
    const st = String(ds.status || "");
    return st === "ERROR_DATASET_LOADING" || st === "ERROR_SCHEMA_LOADING" || st === "INFRA_ERROR";
  }

  function buildFailureExplanation(ds, mode, refLabel, candLabel) {
    if (!ds) return "";
    const st = String(ds.status || "");
    const reason = String(ds.reason || "");
    const goldRes = ds.gold_result || ds.base_result_table || {};
    const predRes = ds.pred_result || ds.pred_result_table || {};
    const gRows = goldRes.total_rows !== undefined ? goldRes.total_rows : (goldRes.rows || []).length;
    const pRows = predRes.total_rows !== undefined ? predRes.total_rows : (predRes.rows || []).length;
    const gCols = (goldRes.columns || []).length;
    const pCols = (predRes.columns || []).length;

    if (mode === "tdg") {
      if (goldRes.error) {
        return `Query execution error on this synthesized dataset: ${goldRes.error}`;
      }
      return `Synthesized ${ds.total_rows ?? ds.num_rows ?? 0} input row(s); target query produced ${gRows} output row(s).`;
    }

    if (st === "ERROR_DATASET_LOADING" || st === "ERROR_SCHEMA_LOADING" || st === "INFRA_ERROR") {
      return `Skipped in this engine (${st}): ${ds.error_message || reason || "Schema/type constraint prevented loading this dataset."}`;
    }
    if (st === "ERROR_SYNTAX" || st === "ERROR_QUERY_EXECUTION" || st === "ERROR") {
      return `Query execution failed on this attack dataset: ${ds.error_message || predRes.error || goldRes.error || reason || st}`;
    }
    if (reason === "row_count_mismatch") {
      return `Row Count Mismatch: ${refLabel} returned ${gRows} row(s), whereas ${candLabel} returned ${pRows} row(s) on this counterexample.`;
    }
    if (reason === "value_mismatch") {
      return `Value Mismatch: Both queries returned ${gRows} row(s), but cell values differ between ${refLabel} and ${candLabel}.`;
    }
    if (reason === "row_order_mismatch") {
      return `Row Order Mismatch: Both queries returned the same ${gRows} row(s), but in a different ORDER BY order.`;
    }
    if (reason === "duplicate_count_mismatch") {
      return `Multiplicity Mismatch: Distinct rows match, but duplicate row counts differ between ${refLabel} and ${candLabel}.`;
    }
    if (reason === "column_order_mismatch" || st === "NEQ_SCO") {
      return `Column Order Mismatch (NEQ_SCO): Output rows match only after permuting column order.`;
    }
    if (reason === "column_count_mismatch") {
      return `Column Count Mismatch: ${refLabel} returned ${gCols} column(s), whereas ${candLabel} returned ${pCols} column(s).`;
    }
    if (st === "EQ_EXEC") {
      return `Outputs Match Identically: Both ${refLabel} and ${candLabel} returned the exact same ${gRows} row(s) on this dataset.`;
    }
    if (ds.error_message) {
      return ds.error_message;
    }
    return reason ? `Discrepancy detected: ${reason}` : "";
  }

  function formatSourceLabel(src) {
    if (!src) return "1-Way";
    const s = String(src).toLowerCase();
    if (s === "pred" || s.startsWith("2-way")) return "2-Way (Candidate)";
    if (s === "gold" || s.startsWith("1-way")) return "1-Way (Reference)";
    return String(src);
  }

  function AttackInspectorSplitView({
    datasets = [],
    mode = "er",
    refLabel = "Reference Query Output",
    candLabel = "Candidate Query Output",
    emptyMessage = "No attack datasets available.",
    onRequestEdit = null,
  }) {
    const isComparisonMode = mode === "er" || mode === "lasso_opt";
    const [filterMode, setFilterMode] = useState("all");
    const manualSelectRef = useRef(false);

    const visibleDatasets = (datasets || []).filter((d) => !isAttackSkipped(d));
    const datasetSignatureKey = visibleDatasets
      .map((d) => {
        const gRows = d.gold_result?.rows ? JSON.stringify(d.gold_result.rows) : "";
        return `${d.dataset_idx || d.idx}:${d.strategy || ""}:${d.insert_sql || ""}:${gRows}`;
      })
      .join("||");

    const getDefaultSelectedId = (list) => {
      const firstDiff = (list || []).find(isAttackDiff);
      if (firstDiff) return firstDiff.dataset_idx || firstDiff.idx;
      const first = (list || [])[0];
      return first ? first.dataset_idx || first.idx : null;
    };

    const [selectedIdx, setSelectedIdx] = useState(() => getDefaultSelectedId(visibleDatasets));
    const [reviewedIds, setReviewedIds] = useState({});

    useEffect(() => {
      setReviewedIds({});
      if (mode === "tdg") {
        manualSelectRef.current = false;
        setSelectedIdx(getDefaultSelectedId(visibleDatasets));
      }
    }, [datasetSignatureKey]);

    useEffect(() => {
      if (!visibleDatasets || visibleDatasets.length === 0) {
        setSelectedIdx(null);
        manualSelectRef.current = false;
        return;
      }
      if (!manualSelectRef.current) {
        const bestId = getDefaultSelectedId(visibleDatasets);
        if (bestId !== null && bestId !== undefined) {
          setSelectedIdx(bestId);
        }
      } else {
        const stillExists = visibleDatasets.some((d) => (d.dataset_idx || d.idx) === selectedIdx);
        if (!stillExists) {
          setSelectedIdx(getDefaultSelectedId(visibleDatasets));
          manualSelectRef.current = false;
        }
      }
    }, [datasets]);

    if (!visibleDatasets || visibleDatasets.length === 0) {
      return e(
        "div",
        { style: { padding: "14px 16px", background: "#f8fafc", border: "1px solid #cbd5e1", borderRadius: 6, color: "#475569" } },
        emptyMessage
      );
    }

    const diffCount = visibleDatasets.filter(isAttackDiff).length;
    const skipCount = 0;
    const passCount = visibleDatasets.filter((d) => !isAttackDiff(d)).length;

    const filteredList = visibleDatasets.filter((d) => {
      if (filterMode === "diff") return isAttackDiff(d);
      if (filterMode === "pass") return !isAttackDiff(d);
      return true;
    });

    const selectedDs =
      visibleDatasets.find((d) => (d.dataset_idx || d.idx) === selectedIdx) ||
      filteredList[0] ||
      visibleDatasets[0];

    const selectedIsDiff = isAttackDiff(selectedDs);
    const selectedIsCounterexample = String(selectedDs?.status || "").startsWith("NEQ");
    const selectedIsSkip = isAttackSkipped(selectedDs);
    const selectedGold = selectedDs?.gold_result || selectedDs?.base_result_table || {};
    const selectedPred = selectedDs?.pred_result || selectedDs?.pred_result_table || {};
    const hasRichDetails =
      selectedDs &&
      (selectedDs.insert_sql !== undefined ||
        selectedDs.tables !== undefined ||
        selectedDs.gold_result !== undefined ||
        selectedDs.base_result_table !== undefined);

    const handleCopyInserts = () => {
      if (navigator.clipboard && selectedDs?.insert_sql) {
        navigator.clipboard.writeText(selectedDs.insert_sql);
        message.success("Copied SQL INSERT statements to clipboard!");
      }
    };

    const selectedDsId = selectedDs ? selectedDs.dataset_idx || selectedDs.idx : null;
    const selectedReviewed = selectedDsId !== null && !!reviewedIds[selectedDsId];
    const showReviewPrompt = mode === "tdg";

    const handleReviewYes = () => {
      if (!selectedDs) return;
      const currentId = selectedDs.dataset_idx || selectedDs.idx;
      setReviewedIds((prev) => ({ ...prev, [currentId]: true }));

      const nextList = filteredList.length > 0 ? filteredList : visibleDatasets;
      const currentPos = nextList.findIndex((d) => (d.dataset_idx || d.idx) === currentId);
      const nextDs = currentPos >= 0 ? nextList[currentPos + 1] : null;
      if (nextDs) {
        manualSelectRef.current = true;
        setSelectedIdx(nextDs.dataset_idx || nextDs.idx);
      }
    };

    const handleReviewNo = () => {
      if (selectedDs) {
        const currentId = selectedDs.dataset_idx || selectedDs.idx;
        setReviewedIds((prev) => {
          if (!prev[currentId]) return prev;
          const next = { ...prev };
          delete next[currentId];
          return next;
        });
      }
      if (typeof onRequestEdit === "function") {
        onRequestEdit(selectedDs);
      }
    };

    return e(
      "div",
      { className: "attack-split-container" },
      // LEFT PANE: All Attacks List
      e(
        "div",
        { className: "attack-list-pane" },
        e(
          "div",
          { className: "attack-list-header" },
          e(
            "div",
            { style: { display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6, flexWrap: "wrap" } },
            e("span", { style: { fontWeight: 700, fontSize: "13px", color: "#0f172a" } }, `All Attacks (${datasets.length})`),
            isComparisonMode
              ? diffCount > 0
                ? e(Tag, { color: "#dc2626", style: { margin: 0, fontWeight: 700, fontSize: "11px" } }, `${diffCount} Diff`)
                : e(Tag, { color: "#059669", style: { margin: 0, fontWeight: 700, fontSize: "11px" } }, "0 Diff")
              : e(Tag, { color: "geekblue", style: { margin: 0, fontWeight: 600, fontSize: "11px" } }, `${datasets.length} Suites`)
          ),
          isComparisonMode
            ? e(
                "div",
                { className: "attack-filter-pills" },
                [
                  { key: "all", label: `All (${datasets.length})` },
                  { key: "diff", label: `Diff (${diffCount})` },
                  { key: "pass", label: `Match (${passCount})` },
                ].map((f) =>
                  e(
                    "button",
                    {
                      key: f.key,
                      type: "button",
                      className: `attack-filter-btn ${filterMode === f.key ? "active" : ""} ${f.key === "diff" && diffCount > 0 ? "has-diff" : ""}`,
                      onClick: () => setFilterMode(f.key),
                    },
                    f.label
                  )
                )
              )
            : null
        ),
        e(
          "div",
          { className: "attack-list-scroll" },
          filteredList.length === 0
            ? e("div", { style: { padding: 16, textAlign: "center", color: "#64748b", fontSize: "12.5px" } }, "No attacks match this filter.")
            : filteredList.map((ds) => {
                const dsId = ds.dataset_idx || ds.idx;
                const dsDiff = isAttackDiff(ds);
                const dsSkip = isAttackSkipped(ds);
                const isSelected = (selectedDs?.dataset_idx || selectedDs?.idx) === dsId;
                const isReviewed = !!reviewedIds[dsId];
                const isTwoWay = String(ds.source || "").toLowerCase() === "pred" || String(ds.source || "").startsWith("2-way");

                return e(
                  "button",
                  {
                    key: dsId,
                    type: "button",
                    onClick: () => {
                      manualSelectRef.current = true;
                      setSelectedIdx(dsId);
                    },
                    className: `attack-list-item ${dsDiff ? "is-diff" : dsSkip ? "is-skip" : "is-normal"} ${isReviewed ? "is-reviewed" : ""} ${isSelected ? "is-selected" : ""}`,
                  },
                  e("span", { className: "attack-item-strategy" }, ds.strategy || ds.strategy_name || "Dataset"),
                  e(
                    "span",
                    { className: "attack-item-badges" },
                    isReviewed
                      ? e("span", { className: "attack-review-check", title: "Marked correct" }, "\u2713")
                      : null,
                    isTwoWay ? e("span", { className: "attack-twoway-dot" }, "2W") : null,
                    isComparisonMode && dsDiff
                      ? e("span", { className: "attack-status-badge badge-diff" }, "DIFF")
                      : isComparisonMode && dsSkip
                      ? e("span", { className: "attack-status-badge badge-skip" }, "SKIP")
                      : null
                  )
                );
              })
        )
      ),

      // RIGHT PANE: Detailed Counterexample & Query Failure Explanation
      e(
        "div",
        { className: "attack-detail-pane" },
        !selectedDs
          ? null
          : !hasRichDetails
          ? e(
              "div",
              { style: { padding: 24, textAlign: "center", color: "#475569" } },
              e("div", { style: { fontWeight: 700, marginBottom: 4 } }, `Selected Attack #${selectedDs.dataset_idx || selectedDs.idx}: ${selectedDs.strategy}`),
              e("div", { style: { fontSize: "13px" } }, "Streaming verification results... full counterexample tables will appear as soon as the round completes.")
            )
          : e(
              "div",
              null,
              // Detail Header
              e(
                "div",
                { className: "attack-detail-header" },
                e(
                  "div",
                  { style: { display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" } },
                  e(
                    Tag,
                    { color: selectedIsDiff ? "#dc2626" : selectedIsSkip ? "orange" : "#1d4ed8", style: { margin: 0, fontWeight: 700, fontSize: "12px" } },
                    `Attack #${selectedDs.dataset_idx || selectedDs.idx}`
                  ),
                  e(
                    "code",
                    { style: { fontWeight: 700, fontSize: "13.5px", color: selectedIsDiff ? "#991b1b" : "#0f172a", wordBreak: "break-all" } },
                    selectedDs.strategy || selectedDs.strategy_name
                  )
                ),
                e(
                  Space,
                  { size: 6, wrap: true },
                  e(Tag, { color: "geekblue", style: { margin: 0, fontSize: "11.5px" } }, `Dataset Source: ${selectedDs.source || "gold"}`),
                  isComparisonMode
                    ? selectedIsDiff
                      ? e(Tag, { color: "#dc2626", style: { margin: 0, fontWeight: 700, fontSize: "11.5px" } }, `DIFFERENT OUTPUTS (${selectedDs.status})`)
                      : selectedIsSkip
                      ? e(Tag, { color: "orange", style: { margin: 0, fontSize: "11.5px" } }, selectedDs.status)
                      : e(Tag, { color: "#059669", style: { margin: 0, fontWeight: 700, fontSize: "11.5px" } }, "MATCHED (EQ_EXEC)")
                    : e(Tag, { color: "blue", style: { margin: 0, fontSize: "11.5px" } }, `${selectedDs.total_rows ?? selectedDs.num_rows ?? 0} input row(s)`)
                )
              ),

              // How It Fails / Attack Explanation Box
              e(
                "div",
                {
                  className: `failure-explain-box ${selectedIsDiff ? "is-diff" : selectedIsSkip ? "is-skip" : isComparisonMode ? "is-match" : "is-info"}`,
                },
                e(
                  "div",
                  { className: "failure-explain-title" },
                  selectedIsDiff
                    ? "\u2717 How This Counterexample Breaks the Candidate Query"
                    : selectedIsSkip
                    ? "! Dataset Loading Notice"
                    : isComparisonMode
                    ? "\u2713 Verification Result on This Attack Dataset"
                    : "Target Semantic Edge Case"
                ),
                e(
                  "div",
                  { className: "failure-explain-text" },
                  buildFailureExplanation(selectedDs, mode, refLabel, candLabel)
                ),
                selectedDs.description
                  ? e(
                      "div",
                      { className: "failure-design-text" },
                      e("strong", null, "Attack Strategy Design: "),
                      selectedDs.description
                    )
                  : null
              ),

              // Query Outputs (Side-by-Side in ER & LASSO-Opt, Single in TDG)
              e(
                "div",
                { style: { marginBottom: 14 } },
                e("div", { className: "detail-sub-heading" }, isComparisonMode ? "Query Execution Comparison" : "Query Execution Output"),
                isComparisonMode
                  ? e(
                      "div",
                      { className: "chart-pair-grid" },
                      e(RelationalGrid, {
                        title: refLabel,
                        columns: selectedGold.columns || [],
                        rows: selectedGold.rows || [],
                        error: selectedGold.error,
                        variant: "expected",
                      }),
                      e(RelationalGrid, {
                        title: candLabel,
                        columns: selectedPred.columns || [],
                        rows: selectedPred.rows || [],
                        error: selectedPred.error || (selectedIsDiff && selectedDs.error_message ? selectedDs.error_message : null),
                        variant: selectedIsDiff ? "actual_diff" : "actual",
                      })
                    )
                  : e(RelationalGrid, {
                      title: "Query Execution Output",
                      columns: selectedGold.columns || [],
                      rows: selectedGold.rows || [],
                      error: selectedGold.error,
                      variant: "expected",
                    })
              ),

              showReviewPrompt
                ? e(
                    "div",
                    { className: `result-review-prompt ${selectedReviewed ? "is-reviewed" : ""}` },
                    e(
                      "div",
                      { className: "result-review-question" },
                      selectedReviewed ? e("span", { className: "result-review-check" }, "\u2713") : null,
                      "Does this result look correct?"
                    ),
                    e(
                      "div",
                      { className: "result-review-actions" },
                      e(
                        Button,
                        {
                          size: "small",
                          type: "primary",
                          onClick: handleReviewYes,
                          style: { minWidth: 58 },
                        },
                        "Yes"
                      ),
                      e(
                        Button,
                        {
                          size: "small",
                          danger: true,
                          onClick: handleReviewNo,
                          style: { minWidth: 58 },
                        },
                        "No"
                      )
                    )
                  )
                : null,

              // Use "counterexample" only when equivalence was refuted.
              e(
                "div",
                { style: { marginBottom: 14 } },
                e(
                  "div",
                  { className: "detail-sub-heading" },
                  `${selectedIsCounterexample ? "Counterexample Database" : "Generated Dataset"} Tables (${(selectedDs.tables || []).length} populated table${(selectedDs.tables || []).length === 1 ? "" : "s"}, ${selectedDs.total_rows ?? selectedDs.num_rows ?? 0} total rows)`
                ),
                selectedDs.tables && selectedDs.tables.length > 0
                  ? e(
                      "div",
                      {
                        style: {
                          display: "grid",
                          gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))",
                          gap: 10,
                        },
                      },
                      selectedDs.tables.map((tbl) =>
                        e(RelationalGrid, {
                          key: tbl.table_name,
                          title: `Table: ${tbl.table_name}`,
                          columns: tbl.columns,
                          rows: tbl.rows,
                          variant: "dataset",
                        })
                      )
                    )
                  : e(
                      "div",
                      { style: { padding: "8px 12px", background: "#f8fafc", border: "1px solid #cbd5e1", borderRadius: 5, fontSize: "12.5px", color: "#475569" } },
                      "Empty Database Instance (0 rows across all tables)"
                    )
              ),

              // SQL INSERT Statements
              e(
                "div",
                null,
                e(
                  "div",
                  { style: { display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 } },
                  e("div", { className: "detail-sub-heading", style: { marginBottom: 0 } }, "SQL INSERT Statements"),
                  selectedDs.insert_sql
                    ? e(Button, { size: "small", onClick: handleCopyInserts }, "Copy SQL")
                    : null
                ),
                renderHighlightedSql(selectedDs.insert_sql || "-- Empty dataset (0 rows across all tables)")
              )
            )
      )
    );
  }

  function StaticDatasetView({ dataset = null, refLabel = "Reference Query Output", candLabel = "Candidate Query Output", showCandidate = true }) {
    if (!dataset) {
      return e(
        "div",
        { className: "static-dataset-empty" },
        "No static database was supplied for this run. Pick one of the built-in examples to see the limited-data comparison."
      );
    }

    const status = String(dataset.status || "EQ_EXEC");
    const missed = status.startsWith("EQ");
    const isError = status.startsWith("ERROR");
    const gold = dataset.gold_result || {};
    const pred = dataset.pred_result || {};
    const tables = dataset.tables || [];
    const totalRows = dataset.total_rows ?? 0;
    const hasCandidate = showCandidate && (pred.columns || pred.rows);

    return e(
      "div",
      { className: "static-dataset-view" },
      e(
        "div",
        { className: `static-dataset-banner ${missed ? "is-missed" : isError ? "is-error" : "is-caught"}` },
        e(
          "div",
          { style: { display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" } },
          e(
            Tag,
            {
              color: missed ? "#b45309" : isError ? "#dc2626" : "#059669",
              style: { margin: 0, fontWeight: 700, fontSize: "11.5px" },
            },
            missed ? "MISSED" : isError ? "ERROR" : status
          ),
          e(
            "strong",
            { style: { fontSize: "13.5px", color: "#0f172a" } },
            missed
              ? "The bug goes unnoticed on this single static database."
              : "This static database already exposes a difference."
          )
        )
      ),

      e("div", { className: "detail-sub-heading" }, "Query Execution Comparison"),
      hasCandidate ? e(
        "div",
        { className: "chart-pair-grid" },
        e(RelationalGrid, {
          title: refLabel,
          columns: gold.columns || [],
          rows: gold.rows || [],
          error: gold.error,
          variant: "expected",
        }),
        e(RelationalGrid, {
          title: candLabel,
          columns: pred.columns || [],
          rows: pred.rows || [],
          error: pred.error || dataset.error_message,
          variant: missed ? "actual" : "actual_diff",
        })
      ) : e(
        "div",
        { className: "chart-single-grid" },
        e(RelationalGrid, {
          title: refLabel,
          columns: gold.columns || [],
          rows: gold.rows || [],
          error: gold.error,
          variant: "expected",
        })
      ),

      e(
        "div",
        { style: { marginTop: 14, marginBottom: 14 } },
        e(
          "div",
          { className: "detail-sub-heading" },
          `Static Database Tables (${tables.length} populated table${tables.length === 1 ? "" : "s"}, ${totalRows} total rows)`
        ),
        tables.length > 0
          ? e(
              "div",
              {
                style: {
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))",
                  gap: 10,
                },
              },
              tables.map((tbl) =>
                e(RelationalGrid, {
                  key: tbl.table_name,
                  title: `Table: ${tbl.table_name}`,
                  columns: tbl.columns,
                  rows: tbl.rows,
                  variant: "dataset",
                })
              )
            )
          : e(
              "div",
              { className: "static-dataset-empty" },
              "The static database contains no rows."
            )
      ),

      e(
        "div",
        null,
        e("div", { className: "detail-sub-heading", style: { marginBottom: 6 } }, "Static SQL INSERT Statements"),
        renderHighlightedSql(dataset.insert_sql || "-- No static rows")
      )
    );
  }

  function AttemptSelectorBar({ attemptNums, selectedAttempt, onSelectAttempt, stepById, mode }) {
    if (!attemptNums || attemptNums.length === 0) return null;
    return e(
      "div",
      { className: "attempt-subtabs-bar" },
      e(
        "span",
        { className: "attempt-subtabs-label" },
        mode === "repair" ? "Repair Cycle:" : "Attempt:"
      ),
      e(
        "div",
        { className: "attempt-subtabs-list" },
        attemptNums.map((att) => {
          const llmStep = stepById[`attempt_${att}_llm`];
          const lassoStep = stepById[`attempt_${att}_lasso`];
          const fbStep = stepById[`attempt_${att}_feedback`];
          const nextLlm = stepById[`attempt_${att + 1}_llm`];

          let attStatus = "idle";
          if (mode === "test") {
            if (lassoStep?.status === "running") attStatus = "running";
            else if (lassoStep?.status === "refuted") attStatus = "refuted";
            else if (lassoStep?.status === "warning") attStatus = "warning";
            else if (lassoStep?.status === "done") attStatus = "done";
          } else if (mode === "repair") {
            if (nextLlm?.status === "running") attStatus = "running";
            else if (lassoStep?.status === "warning") attStatus = "warning";
            else if (fbStep || nextLlm) attStatus = "done";
            else if (lassoStep?.status === "done") attStatus = "pass_no_repair";
          } else {
            if (lassoStep?.status === "running") attStatus = "running";
            else if (lassoStep?.status === "warning") attStatus = "warning";
            else if (lassoStep || llmStep) attStatus = "done";
          }

          const hasScore =
            lassoStep?.data &&
            lassoStep.data.checked !== undefined &&
            lassoStep.data.checked !== null &&
            lassoStep.data.eq !== undefined;
          const pct =
            hasScore && Number(lassoStep.data.checked) > 0
              ? Math.round((Number(lassoStep.data.eq) / Number(lassoStep.data.checked)) * 100)
              : 0;
          const scoreLabel = hasScore ? `${pct}%` : null;

          return e(
            "button",
            {
              key: att,
              type: "button",
              onClick: () => onSelectAttempt(att),
              className: `attempt-subtab-btn ${selectedAttempt === att ? "active" : ""} status-${attStatus}`,
            },
            attStatus === "running"
              ? e("span", { className: "wf-spinner-sm" })
              : attStatus === "refuted"
              ? e("span", { className: "att-dot dot-red" })
              : attStatus === "warning"
              ? e("span", { className: "att-dot dot-amber" })
              : attStatus === "done" || attStatus === "pass_no_repair"
              ? e("span", { className: "att-dot dot-green" })
              : null,
            mode === "repair"
              ? fbStep || nextLlm
                ? `Attempt ${att} \u2192 ${att + 1}`
                : `Attempt ${att}`
              : `Attempt ${att}`,
            scoreLabel ? e("span", { className: "attempt-score-pill" }, scoreLabel) : null
          );
        })
      )
    );
  }

  function TimingBarsSection({ d }) {
    if (!d || d.base_ms === undefined || d.base_ms === null) return null;
    const items = [
      { label: "Original Query", ms: d.base_ms, color: "#64748b", tag: "1.00x Baseline" },
    ];
    if (d.candidate_ms !== undefined && d.candidate_ms !== null) {
      items.push({
        label: "Initial Candidate",
        ms: d.candidate_ms,
        color: "#d97706",
        tag: d.candidate_speedup_vs_base ? `${d.candidate_speedup_vs_base}x vs original` : "Candidate",
      });
    }
    if (d.verified_ms) {
      items.push({
        label: "Final LASSO-Verified Query",
        ms: d.verified_ms,
        color: "#059669",
        tag: d.speedup_vs_base ? `${d.speedup_vs_base}x Speed` : "Verified",
      });
    }
    const maxMs = Math.max(...items.map((x) => x.ms || 0.001), 0.001);

    return e(
      "div",
      { style: { marginTop: 14 } },
      e("div", { className: "detail-sub-heading" }, "Warm-Cache PostgreSQL Execution Timing"),
      e(
        "div",
        { className: "timing-bars-box" },
        items.map((it) => {
          const pct = Math.max(4, Math.min(100, ((it.ms || 0) / maxMs) * 100));
          return e(
            "div",
            { key: it.label, className: "timing-bar-row" },
            e(
              "div",
              { className: "timing-bar-meta" },
              e("span", { style: { fontWeight: 600, color: "#0f172a" } }, it.label),
              e(
                Space,
                { size: 8 },
                e("span", { className: "code-font", style: { fontWeight: 700, fontSize: "12.5px" } }, `${it.ms} ms`),
                e(Tag, { color: it.color, style: { margin: 0, fontWeight: 700, fontSize: "11px" } }, it.tag)
              )
            ),
            e(
              "div",
              { className: "timing-bar-track" },
              e("div", {
                className: "timing-bar-fill",
                style: { width: `${pct}%`, background: it.color },
              })
            )
          );
        })
      )
    );
  }

  function FinalOutcomeCard({ summary }) {
    if (!summary) return null;
    const isVerified = summary.verdict === "VERIFIED_OPTIMIZED";
    const sp = summary.timing?.speedup_vs_base;

    const handleCopySql = () => {
      if (navigator.clipboard && summary.final_sql) {
        navigator.clipboard.writeText(summary.final_sql);
        message.success("Copied final SQL to clipboard!");
      }
    };

    return e(
      "div",
      {
        className: isVerified ? "neq-refuted-banner" : "lasso-gate-fallback-banner",
        style: { marginBottom: 14 },
      },
      e(
        "div",
        {
          style: {
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            flexWrap: "wrap",
            gap: 10,
            marginBottom: 12,
          },
        },
        e(
          Space,
          { size: 8, wrap: true },
          e(
            Tag,
            {
              color: isVerified ? "#059669" : "#d97706",
              style: { fontSize: "13px", fontWeight: 700, padding: "3px 10px", margin: 0 },
            },
            isVerified
              ? sp
                ? `\u2713 Verified \u00B7 ${sp}x Speed`
                : "\u2713 Verified"
              : "\u26E8 Soundness Gate Triggered: Kept Original Query Safely"
          ),
          e(Tag, null, `${summary.attempts_used} Attempt${summary.attempts_used === 1 ? "" : "s"}`),
          e(Tag, null, `Total Time: ${formatDurationBadge(summary.total_wall_ms)}`)
        ),
        e(
          Button,
          { size: "small", onClick: handleCopySql },
          "Copy Final SQL"
        )
      ),
      summary.attempts && summary.attempts.length > 0
        ? e(
            "div",
            { style: { display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 12 } },
            summary.attempts.map((attItem) => {
              const color =
                attItem.status === "VERIFIED"
                  ? "green"
                  : attItem.status === "INVALID"
                  ? "orange"
                  : "red";
              const pct =
                attItem.total && Number(attItem.total) > 0
                  ? Math.round((Number(attItem.matched ?? 0) / Number(attItem.total)) * 100)
                  : 0;
              return e(
                Tag,
                { key: attItem.attempt, color, style: { margin: 0, fontWeight: 600 } },
                `Attempt #${attItem.attempt}: ${pct}%`
              );
            })
          )
        : null,
      e(
        "div",
        { className: "chart-pair-grid" },
        e(
          "div",
          null,
          e(
            "div",
            { style: { fontWeight: 700, fontSize: "13px", marginBottom: 6, color: "#334155" } },
            `Original Slow SQL${summary.timing?.base_ms ? ` (${summary.timing.base_ms} ms)` : ""}`
          ),
          renderHighlightedSql(summary.base_sql)
        ),
        e(
          "div",
          null,
          e(
            "div",
            { style: { fontWeight: 700, fontSize: "13px", marginBottom: 6, color: "#059669" } },
            isVerified
              ? `Final LASSO-Verified Optimized SQL${summary.timing?.verified_ms ? ` (${summary.timing.verified_ms} ms)` : ""}`
              : "Fallback SQL (Original Retained)"
          ),
          renderHighlightedSql(summary.final_sql)
        )
      )
    );
  }

  function LassoOptWorkflowTabs({ steps, running, finalSummary }) {
    const [activeTab, setActiveTab] = useState("initial_prompt");
    const [selectedAttempt, setSelectedAttempt] = useState(1);
    const manualTabRef = useRef(false);
    const manualAttRef = useRef(false);

    const stepById = {};
    (steps || []).forEach((s) => {
      stepById[s.id] = s;
    });

    const attemptNumsSet = new Set();
    (steps || []).forEach((s) => {
      if (s.attempt) attemptNumsSet.add(Number(s.attempt));
    });
    const attemptNums = Array.from(attemptNumsSet).sort((a, b) => a - b);
    if (attemptNums.length === 0 && steps && steps.length > 0) {
      attemptNums.push(1);
    }
    const maxAttempt = attemptNums.length > 0 ? attemptNums[attemptNums.length - 1] : 1;

    const hadLoopback = (steps || []).some(
      (s) => s.phase === "build_feedback" || (s.attempt && s.attempt > 1)
    );

    // Reset manual flags when a fresh run starts
    useEffect(() => {
      if (running && (!steps || steps.length <= 1)) {
        manualTabRef.current = false;
        manualAttRef.current = false;
        setActiveTab("initial_prompt");
        setSelectedAttempt(1);
      }
    }, [running, steps?.length]);

    // Auto-track live workflow stage & latest attempt unless user clicked manually
    useEffect(() => {
      if (!steps || steps.length === 0) return;
      if (!manualAttRef.current) {
        setSelectedAttempt(maxAttempt);
      }
      if (manualTabRef.current) return;

      if (finalSummary) {
        setActiveTab("final");
        return;
      }
      const last = steps[steps.length - 1];
      if (!last) return;
      if (last.phase === "prepare" || (last.phase === "llm_generate" && last.attempt === 1)) {
        setActiveTab("initial_prompt");
      } else if (last.phase === "lasso_suite") {
        setActiveTab("data_gen");
      } else if (last.phase === "lasso_verify") {
        setActiveTab("test");
      } else if (last.phase === "build_feedback" || (last.phase === "llm_generate" && last.attempt > 1)) {
        setActiveTab("repair");
      } else if (last.phase === "benchmark_timing") {
        setActiveTab("final");
      }
    }, [steps, finalSummary, maxAttempt]);

    // Compute per-step status & concise sub-label
    const prepStep = stepById["step_prepare"];
    const suiteStep = stepById["step_lasso_suite"];
    const a1LlmStep = stepById["attempt_1_llm"];
    const benchStep = stepById["step_benchmark_timing"];

    const stepMeta = {
      initial_prompt: { status: "idle", sub: "Schema + Prompt" },
      data_gen: { status: "idle", sub: "Synthesize DBs" },
      test: { status: "idle", sub: "LASSO Verify" },
      repair: { status: "idle", sub: "Feedback Repair" },
      final: { status: "idle", sub: "Verified Result" },
    };

    if (prepStep || a1LlmStep) {
      if (prepStep?.status === "running" || a1LlmStep?.status === "running") {
        stepMeta.initial_prompt = { status: "running", sub: "Generating..." };
      } else if (a1LlmStep?.status === "error" || prepStep?.status === "error") {
        stepMeta.initial_prompt = { status: "error", sub: "Error" };
      } else if (a1LlmStep) {
        stepMeta.initial_prompt = {
          status: "done",
          sub: "Ready",
        };
      } else if (prepStep) {
        stepMeta.initial_prompt = { status: "done", sub: `${prepStep.data?.table_count || 0} tables` };
      }
    }

    if (suiteStep) {
      if (suiteStep.status === "running") {
        stepMeta.data_gen = { status: "running", sub: "Synthesizing..." };
      } else {
        const nDs = suiteStep.data?.num_datasets || 0;
        stepMeta.data_gen = { status: "done", sub: `${nDs} datasets` };
      }
    }

    const testSteps = attemptNums.map((a) => stepById[`attempt_${a}_lasso`]).filter(Boolean);
    const latestTest = testSteps[testSteps.length - 1];
    if (latestTest) {
      if (latestTest?.status === "running") {
        const chk = latestTest?.data?.checked;
        stepMeta.test = { status: "running", sub: chk ? `${chk} tested...` : "Testing..." };
      } else if (latestTest?.status === "done") {
        stepMeta.test = { status: "done", sub: `All ${latestTest.data?.eq || 0} matched` };
      } else if (latestTest?.status === "refuted") {
        const diffN = latestTest?.data?.failed;
        stepMeta.test = {
          status: "refuted",
          sub: diffN ? `${diffN} refuted` : "Refuted",
        };
      }
    }

    const fbSteps = attemptNums.map((a) => stepById[`attempt_${a}_feedback`]).filter(Boolean);
    const repairLlmSteps = attemptNums.filter((a) => a > 1).map((a) => stepById[`attempt_${a}_llm`]).filter(Boolean);
    const latestRepairLlm = repairLlmSteps[repairLlmSteps.length - 1];
    if (latestRepairLlm?.status === "running") {
      stepMeta.repair = { status: "running", sub: `Round ${latestRepairLlm.attempt}...` };
    } else if (hadLoopback) {
      stepMeta.repair = {
        status: "done",
        sub: `${Math.max(fbSteps.length, repairLlmSteps.length)} repair(s)`,
      };
    } else if (finalSummary && finalSummary.verdict === "VERIFIED_OPTIMIZED") {
      stepMeta.repair = { status: "done", sub: "Not needed" };
    }

    if (benchStep?.status === "running") {
      stepMeta.final = { status: "running", sub: "Timing PG16..." };
    } else if (finalSummary) {
      const sp = finalSummary.timing?.speedup_vs_base;
      stepMeta.final = {
        status: finalSummary.verdict === "VERIFIED_OPTIMIZED" ? "done" : "warning",
        sub: sp ? `${sp}x Speedup` : finalSummary.verdict === "VERIFIED_OPTIMIZED" ? "Verified" : "Gated",
      };
    }

    // Resolve attempt selection for Steps 2, 3, 4
    const repairAttempts = attemptNums.filter(
      (a) => stepById[`attempt_${a}_feedback`] || stepById[`attempt_${a + 1}_llm`]
    );
    const effectiveRepairAttempts = repairAttempts.length > 0 ? repairAttempts : attemptNums;
    const activeAtt = attemptNums.includes(selectedAttempt) ? selectedAttempt : attemptNums[0] || 1;
    const activeRepairAtt = effectiveRepairAttempts.includes(selectedAttempt)
      ? selectedAttempt
      : effectiveRepairAttempts[0] || 1;

    const handleSelectStepTab = (key) => {
      manualTabRef.current = true;
      setActiveTab(key);
    };

    const handleSelectAttempt = (att) => {
      manualAttRef.current = true;
      setSelectedAttempt(att);
    };

    // Build data for Step 2 (LASSO Data Generation) for activeAtt
    const buildDataGenListForAttempt = (att) => {
      const basePreview = suiteStep?.data?.datasets_preview || [];
      const lassoStep = stepById[`attempt_${att}_lasso`];
      const twoWayItems = (lassoStep?.data?.datasets_log || []).filter((x) =>
        String(x.source || "").toLowerCase().startsWith("2-way")
      );
      if (twoWayItems.length === 0) return basePreview;
      return [
        ...basePreview,
        ...twoWayItems.map((item, idx) => ({
          ...item,
          idx: basePreview.length + idx + 1,
          dataset_idx: basePreview.length + idx + 1,
        })),
      ];
    };

    const renderStepContent = () => {
      if (activeTab === "initial_prompt") {
        const dPrep = prepStep?.data || {};
        const dLlm = a1LlmStep?.data || {};
        return e(
          "div",
          null,
          e(
            "div",
            { className: "step-panel-head" },
            e("div", { className: "step-panel-title" }, "Step 1: Initial LLM Generation"),
            prepStep?.detail
              ? e("div", { className: "step-panel-sub" }, prepStep.detail)
              : null
          ),
          a1LlmStep
            ? e(
                "div",
                null,
                dLlm.candidate_sql
                  ? e(
                      "div",
                      { style: { marginBottom: 14 } },
                      e(
                        "div",
                        { style: { marginBottom: 6 } },
                        e("div", { className: "detail-sub-heading", style: { marginBottom: 0 } }, "Initial LLM Optimized SQL (Attempt #1)")
                      ),
                      renderHighlightedSql(dLlm.candidate_sql)
                    )
                  : e(Alert, { type: "info", showIcon: true, message: a1LlmStep.detail || "Generating initial optimized SQL..." }),
                dLlm.prompt
                  ? e(
                      "div",
                      null,
                      e("div", { className: "detail-sub-heading" }, "Exact Prompt Sent to LLM"),
                      e("pre", { className: "sql-highlighted-block", style: { maxHeight: 340 } }, dLlm.prompt)
                    )
                  : null
              )
            : e(
                "div",
                { className: "step-waiting-note" },
                running ? "Preparing schema DDL and generating initial prompt..." : "Run LASSO-Opt to view Step 1."
              )
        );
      }

      if (activeTab === "data_gen") {
        const dsList = buildDataGenListForAttempt(activeAtt);
        const families = suiteStep?.data?.strategy_families || [];
        return e(
          "div",
          null,
          e(
            "div",
            { className: "step-panel-head" },
            e("div", { className: "step-panel-title" }, "Step 2: LASSO Test Data Generation"),
            suiteStep?.detail ? e("div", { className: "step-panel-sub" }, suiteStep.detail) : null
          ),
          e(AttemptSelectorBar, {
            attemptNums,
            selectedAttempt: activeAtt,
            onSelectAttempt: handleSelectAttempt,
            stepById,
            mode: "data_gen",
          }),
          families.length > 0
            ? e(
                "div",
                { style: { display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 12 } },
                families.map((fam) =>
                  e(
                    Tag,
                    {
                      key: fam,
                      className: "code-font",
                      style: { fontSize: "11.5px", margin: 0, background: "#eff6ff", borderColor: "#bfdbfe", color: "#1e3a8a" },
                    },
                    fam
                  )
                )
              )
            : null,
          dsList.length > 0
            ? e(AttackInspectorSplitView, {
                datasets: dsList,
                mode: "tdg",
                refLabel: "Generated Test Dataset",
              })
            : e(
                "div",
                { className: "step-waiting-note" },
                running ? "Synthesizing targeted micro-databases..." : "No synthesized datasets yet."
              )
        );
      }

      if (activeTab === "test") {
        const llmStep = stepById[`attempt_${activeAtt}_llm`];
        const lassoStep = stepById[`attempt_${activeAtt}_lasso`];
        const lData = lassoStep?.data || {};
        const hasAttemptScore =
          lData.checked !== undefined && lData.checked !== null && lData.eq !== undefined;
        const attemptPct =
          hasAttemptScore && Number(lData.checked) > 0
            ? Math.round((Number(lData.eq) / Number(lData.checked)) * 100)
            : 0;
        const attemptScoreTag = hasAttemptScore
          ? e(
              Tag,
              {
                color: lData.eq === lData.checked && lData.checked > 0 ? "green" : lData.eq > 0 ? "orange" : "red",
                style: { margin: 0, fontWeight: 700, fontSize: "12.5px" },
              },
              `Score: ${attemptPct}%`
            )
          : null;

        return e(
          "div",
          null,
          e(
            "div",
            { className: "step-panel-head" },
            e(
              "div",
              { style: { display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 8 } },
              e("div", { className: "step-panel-title" }, "Step 3: Execution Test"),
              attemptScoreTag
            ),
            lassoStep?.detail ? e("div", { className: "step-panel-sub" }, lassoStep.detail) : null
          ),
          e(AttemptSelectorBar, {
            attemptNums,
            selectedAttempt: activeAtt,
            onSelectAttempt: handleSelectAttempt,
            stepById,
            mode: "test",
          }),
          llmStep && llmStep.data?.candidate_sql
            ? e(
                "div",
                { style: { marginBottom: 12 } },
                e(
                  "div",
                  {
                    style: {
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      marginBottom: 4,
                    },
                  },
                  e(
                    "span",
                    { style: { fontWeight: 700, fontSize: "12.5px", color: "#334155" } },
                    `Generated Query (Attempt #${activeAtt})`
                  ),
                  llmStep.elapsed_ms
                    ? e("span", { style: { fontSize: "11.5px", color: "#64748b" } }, formatDurationBadge(llmStep.elapsed_ms))
                    : null
                ),
                e(
                  "div",
                  { style: { maxHeight: 140, overflowY: "auto", fontSize: "12px", borderRadius: 6 } },
                  renderHighlightedSql(llmStep.data.candidate_sql)
                )
              )
            : null,
          lassoStep && lData.datasets_log && lData.datasets_log.length > 0
            ? e(AttackInspectorSplitView, {
                datasets: lData.datasets_log,
                mode: "lasso_opt",
                refLabel: "Original Slow Query (Expected)",
                candLabel: `Attempt #${activeAtt} Rewrite (Actual)`,
              })
            : lData.skipped_reason || llmStep?.data?.no_rewrite || llmStep?.data?.static_error
            ? e(Alert, {
                type: "warning",
                showIcon: true,
                message: `Attempt #${activeAtt} · Score: ${attemptPct}%`,
                description:
                  lData.skipped_reason ||
                  (llmStep?.data?.no_rewrite
                    ? "Candidate SQL was identical to the original slow query (no optimization rewrite), so equivalence verification was skipped before Repair."
                    : `Static SQL validation failed (${llmStep?.data?.static_error}), so equivalence verification was skipped before Repair.`),
              })
            : e(
                "div",
                { className: "step-waiting-note" },
                running
                  ? `Executing Attempt #${activeAtt} across synthesized LASSO datasets...`
                  : `Attempt #${activeAtt} completed without LASSO dataset results.`
              )
        );
      }

      if (activeTab === "repair") {
        const fbStep = stepById[`attempt_${activeRepairAtt}_feedback`];
        const nextLlmStep = stepById[`attempt_${activeRepairAtt + 1}_llm`];
        const lassoStep = stepById[`attempt_${activeRepairAtt}_lasso`];
        const fbData = fbStep?.data || {};
        const nextData = nextLlmStep?.data || {};
        const repLData = lassoStep?.data || {};
        const repPct =
          repLData.checked !== undefined && repLData.checked !== null && Number(repLData.checked) > 0 && repLData.eq !== undefined
            ? Math.round((Number(repLData.eq) / Number(repLData.checked)) * 100)
            : 0;
        const repScoreTag =
          repLData.checked !== undefined && repLData.checked !== null && repLData.eq !== undefined
            ? e(
                Tag,
                {
                  color: repLData.eq === repLData.checked && repLData.checked > 0 ? "green" : repLData.eq > 0 ? "orange" : "red",
                  style: { margin: 0, fontWeight: 700, fontSize: "12.5px" },
                },
                `Attempt #${activeRepairAtt}: ${repPct}%`
              )
            : null;

        return e(
          "div",
          null,
          e(
            "div",
            { className: "step-panel-head" },
            e(
              "div",
              { style: { display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 8 } },
              e("div", { className: "step-panel-title" }, "Step 4: Feedback-Guided Repair"),
              repScoreTag
            ),
            fbStep?.detail ? e("div", { className: "step-panel-sub" }, fbStep.detail) : null
          ),
          e(AttemptSelectorBar, {
            attemptNums: effectiveRepairAttempts,
            selectedAttempt: activeRepairAtt,
            onSelectAttempt: handleSelectAttempt,
            stepById,
            mode: "repair",
          }),
          fbStep || nextLlmStep
            ? e(
                "div",
                null,
                nextLlmStep
                  ? e(
                      "div",
                      { style: { marginBottom: 14 } },
                      e(
                        "div",
                        { style: { display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 8, marginBottom: 6 } },
                        e(
                          "div",
                          { className: "detail-sub-heading", style: { marginBottom: 0 } },
                          `Repaired SQL Rewrite (Attempt #${activeRepairAtt + 1})`
                        )
                      ),
                      nextData.candidate_sql
                        ? renderHighlightedSql(nextData.candidate_sql)
                        : e(Alert, { type: "info", showIcon: true, message: nextLlmStep.detail || "Generating repaired SQL..." })
                    )
                  : null,
                fbData.feedback
                  ? e(
                      "div",
                      { style: { marginBottom: 14 } },
                      e("div", { className: "detail-sub-heading" }, `Counterexample Feedback Sent from Attempt #${activeRepairAtt}`),
                      e("pre", { className: "sql-highlighted-block", style: { maxHeight: 320 } }, fbData.feedback)
                    )
                  : null,
                nextData.prompt
                  ? e(Collapse, {
                      size: "small",
                      items: [
                        {
                          key: "repair-prompt",
                          label: `Inspect Full Repair Prompt Sent for Attempt #${activeRepairAtt + 1}`,
                          children: e("pre", { className: "sql-highlighted-block", style: { maxHeight: 320 } }, nextData.prompt),
                        },
                      ],
                    })
                  : null
              )
            : lassoStep?.status === "done"
            ? e(Alert, {
                type: "success",
                showIcon: true,
                message: `No Repair Needed for Attempt #${activeRepairAtt}`,
                description: `Attempt #${activeRepairAtt} passed all ${lassoStep.data?.eq || 0} adversarial LASSO datasets on the first try.`,
              })
            : e(
                "div",
                { className: "step-waiting-note" },
                running ? "Waiting for Test phase results..." : "No repair round triggered for this attempt."
              )
        );
      }

      // Tab 5: Final
      return e(
        "div",
        null,
        e(
          "div",
          { className: "step-panel-head" },
          e("div", { className: "step-panel-title" }, "Step 5: Final Verified Rewrite & Speedup"),
          benchStep?.detail ? e("div", { className: "step-panel-sub" }, benchStep.detail) : null
        ),
        finalSummary
          ? e(
              "div",
              null,
              e(FinalOutcomeCard, { summary: finalSummary }),
              e(TimingBarsSection, { d: finalSummary.timing || benchStep?.data }),
              finalSummary.base_result_table || finalSummary.final_result_table
                ? e(
                    "div",
                    { style: { marginTop: 18 } },
                    e(
                      "div",
                      { className: "detail-sub-heading" },
                      `Actual Database Output Comparison (${finalSummary.db || "Live DB"})`
                    ),
                    e(
                      "div",
                      { className: "chart-pair-grid" },
                      e(RelationalGrid, {
                        title: `Original Slow Query Output (${finalSummary.base_result_table?.total_rows ?? 0} total row(s))`,
                        columns: finalSummary.base_result_table?.columns || [],
                        rows: finalSummary.base_result_table?.rows || [],
                        error: finalSummary.base_result_table?.error,
                        variant: "expected",
                      }),
                      e(RelationalGrid, {
                        title: `Final Query Output (${finalSummary.final_result_table?.total_rows ?? 0} total row(s))`,
                        columns: finalSummary.final_result_table?.columns || [],
                        rows: finalSummary.final_result_table?.rows || [],
                        error: finalSummary.final_result_table?.error,
                        variant: "actual",
                      })
                    )
                  )
                : null
            )
          : benchStep
          ? e(
              "div",
              null,
              e(Alert, { type: "info", showIcon: true, message: benchStep.title, description: benchStep.detail }),
              e(TimingBarsSection, { d: benchStep.data })
            )
          : e(
              "div",
              { className: "step-waiting-note" },
              running ? "Completing verification and timing..." : "Final verified query and speedup metrics will appear here."
            )
      );
    };

    return e(
      "div",
      { className: "opt-workflow-wrap" },
      // Loopback Arrow Connecting Step 4 (Repair) -> Step 2 (LASSO Data Generation) from above
      e(
        "div",
        { className: `opt-loopback-svg-wrap ${hadLoopback ? "is-active" : ""}` },
        e(
          "svg",
          {
            viewBox: "0 0 1000 44",
            preserveAspectRatio: "none",
            className: "opt-loopback-svg",
            "aria-hidden": "true",
          },
          e("path", {
            d: "M 705 42 L 705 16 Q 705 10 699 10 L 301 10 Q 295 10 295 16 L 295 36",
            fill: "none",
            stroke: hadLoopback ? "#dc2626" : "#94a3b8",
            strokeWidth: hadLoopback ? "2.4" : "1.6",
            strokeDasharray: hadLoopback ? "none" : "5 4",
          }),
          e("polygon", {
            points: "289,33 301,33 295,43",
            fill: hadLoopback ? "#dc2626" : "#94a3b8",
          })
        ),
        e(
          "span",
          { className: `opt-loopback-label ${hadLoopback ? "is-active" : ""}` },
          hadLoopback
            ? "\u21BA Counterexample Feedback Loop (Repair \u2192 Re-Test)"
            : "\u21BA Counterexample Feedback Loop (Repair \u2192 Re-Test)"
        )
      ),

      // Horizontal 5-Step Clickable Connected Tab Bar with Arrow Connectors
      e(
        "div",
        { className: "opt-steps-bar", role: "tablist" },
        OPT_TAB_STEPS.map((st, idx) => {
          const meta = stepMeta[st.key] || { status: "idle", sub: "" };
          const isActive = activeTab === st.key;
          return e(
            React.Fragment,
            { key: st.key },
            e(
              "button",
              {
                type: "button",
                role: "tab",
                "aria-selected": isActive,
                onClick: () => handleSelectStepTab(st.key),
                className: `opt-step-tab state-${meta.status} ${isActive ? "active" : ""}`,
              },
              e(
                "div",
                { className: "opt-step-tab-top" },
                e("span", { className: "opt-step-num" }, st.num),
                e("span", { className: "opt-step-label" }, st.label),
                e(StatusGlyph, { status: meta.status })
              ),
              e("div", { className: "opt-step-sub" }, meta.sub)
            ),
            idx < OPT_TAB_STEPS.length - 1
              ? e(
                  "div",
                  { className: "opt-step-connector", "aria-hidden": "true" },
                  "\u2192"
                )
              : null
          );
        })
      ),

      // Connected Step Content Panel
      e(
        "div",
        { className: "opt-step-panel" },
        renderStepContent()
      )
    );
  }

  function LassoOptPanel() {
    const [presetsPayload, setPresetsPayload] = useState(null);
    const [loadingPresets, setLoadingPresets] = useState(true);

    const [selectedPresetKey, setSelectedPresetKey] = useState("");
    const [dbId, setDbId] = useState("university");
    const [effiId, setEffiId] = useState("");
    const [schemaText, setSchemaText] = useState("");
    const [baseSqlText, setBaseSqlText] = useState("");
    const [selectedModel, setSelectedModel] = useState("gemini-3.1-flash-lite");
    const [apiKey, setApiKey] = useState("");
    const [apiKeyDraft, setApiKeyDraft] = useState("");
    const [apiKeyDialogOpen, setApiKeyDialogOpen] = useState(false);

    const [ddlViewMode, setDdlViewMode] = useState("er");
    const [ddlExpanded, setDdlExpanded] = useState(false);
    const [running, setRunning] = useState(false);
    const [elapsedTickerSec, setElapsedTickerSec] = useState(0);
    const [steps, setSteps] = useState([]);
    const [finalSummary, setFinalSummary] = useState(null);
    const [workflowError, setWorkflowError] = useState(null);
    const [sqlCompileError, setSqlCompileError] = useState(null);

    const abortRef = useRef(null);

    useEffect(() => {
      let cancelled = false;
      (async () => {
        try {
          const res = await fetch("/api/lasso_opt_presets");
          if (!res.ok) throw new Error(`HTTP ${res.status}`);
          const data = await res.json();
          if (cancelled) return;
          setPresetsPayload(data);
          if (data.default_model) {
            setSelectedModel(data.default_model);
          }
          const first = (data.presets || [])[0];
          if (first) {
            setSelectedPresetKey(first.key);
            setDbId(first.db);
            setEffiId(first.effi_id || "");
            setSchemaText(first.schema || "");
            setBaseSqlText(first.base_sql || "");
          }
        } catch (err) {
          if (!cancelled) {
            setWorkflowError(
              "Live LASSO-Opt requires the Python backend server (`python3 web/server.py`). Error: " + String(err)
            );
          }
        } finally {
          if (!cancelled) setLoadingPresets(false);
        }
      })();
      return () => {
        cancelled = true;
        if (abortRef.current) abortRef.current.abort();
      };
    }, []);

    useEffect(() => {
      if (!running) return;
      const t0 = Date.now();
      setElapsedTickerSec(0);
      const timer = setInterval(() => {
        setElapsedTickerSec(((Date.now() - t0) / 1000).toFixed(1));
      }, 100);
      return () => clearInterval(timer);
    }, [running]);

    const applyPreset = (key) => {
      setSelectedPresetKey(key);
      const found = (presetsPayload?.presets || []).find((p) => p.key === key);
      if (!found) return;
      setDbId(found.db);
      setEffiId(found.effi_id || "");
      setSchemaText(found.schema || "");
      setBaseSqlText(found.base_sql || "");
      setSteps([]);
      setFinalSummary(null);
      setWorkflowError(null);
      setSqlCompileError(null);
    };

    const handleDbChange = (nextDb) => {
      setDbId(nextDb);
      const dbMeta = (presetsPayload?.databases || []).find((d) => d.id === nextDb);
      if (dbMeta && dbMeta.schema) {
        setSchemaText(dbMeta.schema);
      }
      const prevPreset = (presetsPayload?.presets || []).find((p) => p.key === selectedPresetKey);
      const matchingPreset = (presetsPayload?.presets || []).find((p) => p.db === nextDb);
      if (
        matchingPreset &&
        (!baseSqlText.trim() || (prevPreset && baseSqlText.trim() === (prevPreset.base_sql || "").trim()))
      ) {
        setSelectedPresetKey(matchingPreset.key);
        setEffiId(matchingPreset.effi_id || "");
        setBaseSqlText(matchingPreset.base_sql || "");
      } else {
        setSelectedPresetKey("");
        setEffiId("");
      }
      setSteps([]);
      setFinalSummary(null);
      setWorkflowError(null);
      setSqlCompileError(null);
    };

    const handleStop = () => {
      if (abortRef.current) {
        abortRef.current.abort();
        abortRef.current = null;
      }
      setRunning(false);
    };

    const handleReset = () => {
      if (abortRef.current) {
        abortRef.current.abort();
        abortRef.current = null;
      }
      setRunning(false);
      setElapsedTickerSec(0);
      setSteps([]);
      setFinalSummary(null);
      setWorkflowError(null);
      setSqlCompileError(null);
      setSelectedModel(presetsPayload?.default_model || "gemini-3.1-flash-lite");
      setApiKey("");
      const first = (presetsPayload?.presets || [])[0];
      if (first) {
        setSelectedPresetKey(first.key);
        setDbId(first.db);
        setEffiId(first.effi_id || "");
        setSchemaText(first.schema || "");
        setBaseSqlText(first.base_sql || "");
      } else {
        setSelectedPresetKey("");
        setDbId("university");
        setEffiId("");
        setBaseSqlText("");
      }
    };

    const handleRunWorkflow = async (requestApiKey = apiKey) => {
      const selectedPreset = (presetsPayload?.presets || []).find((p) => p.key === selectedPresetKey);
      const isOfflineReplay = Boolean(
        selectedPreset &&
          selectedPreset.offline_replay &&
          baseSqlText.trim() === String(selectedPreset.base_sql || "").trim() &&
          dbId === selectedPreset.db &&
          schemaText.trim() === String(selectedPreset.schema || "").trim()
      );
      if (!isOfflineReplay && !requestApiKey.trim()) {
        setApiKeyDraft("");
        setApiKeyDialogOpen(true);
        return;
      }
      if (abortRef.current) abortRef.current.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      setRunning(true);
      setSteps([]);
      setFinalSummary(null);
      setWorkflowError(null);
      setSqlCompileError(null);

      const upsertStep = (incoming) => {
        setSteps((prev) => {
          const idx = prev.findIndex((s) => s.id === incoming.id);
          if (idx === -1) return [...prev, incoming];
          const copy = prev.slice();
          copy[idx] = { ...copy[idx], ...incoming };
          return copy;
        });
      };

      try {
        const res = await fetch("/api/lasso_opt_stream", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          signal: controller.signal,
          body: JSON.stringify({
            db: dbId,
            preset_key: selectedPresetKey,
            effi_id: effiId,
            schema: schemaText,
            base_sql: baseSqlText,
            model: selectedModel,
            max_rounds: 10,
            use_cache: true,
            run_timing: true,
            api_key: requestApiKey.trim(),
          }),
        });

        if (!res.ok) {
          const errObj = await res.json().catch(() => ({}));
          throw new Error(errObj.error || `Server returned HTTP ${res.status}`);
        }

        const reader = res.body.getReader();
        const decoder = new TextDecoder("utf-8");
        let buffer = "";

        const processBlock = (block) => {
          if (!block.trim()) return;
          let evName = "message";
          const dataLines = [];
          block.split("\n").forEach((line) => {
            if (line.startsWith("event:")) {
              evName = line.slice(6).trim();
            } else if (line.startsWith("data:")) {
              dataLines.push(line.slice(5).trim());
            }
          });
          if (dataLines.length === 0) return;
          try {
            const payload = JSON.parse(dataLines.join("\n"));
            if (evName === "step_update") {
              upsertStep(payload);
            } else if (evName === "workflow_complete") {
              setFinalSummary(payload);
            } else if (evName === "workflow_error") {
              const msg = payload.message || "Workflow error occurred.";
              const isSqlErr =
                Boolean(payload.is_sql_error) ||
                /invalid sql query|sql syntax parse error|postgresql compilation error|schema compilation error|expected exactly 1 sql statement|only read-only select|syntax error/i.test(
                  msg
                );
              if (isSqlErr) {
                setSqlCompileError(payload.sql_error || msg);
                setWorkflowError(null);
                setSteps([]);
              } else {
                setWorkflowError(msg);
              }
            }
          } catch (_) {
            // Ignore malformed partial chunk
          }
        };

        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const parts = buffer.split("\n\n");
          buffer = parts.pop() || "";
          parts.forEach(processBlock);
        }
        if (buffer.trim()) {
          processBlock(buffer);
        }
      } catch (err) {
        if (err.name !== "AbortError") {
          setWorkflowError(String(err.message || err));
        }
      } finally {
        setRunning(false);
      }
    };

    const universityPresets = (presetsPayload?.presets || []).filter((p) => p.category === "university");
    const effiPresets = (presetsPayload?.presets || []).filter((p) => p.category === "effi_sql");

    const groupedPresetOptions = [];
    if (universityPresets.length > 0) {
      groupedPresetOptions.push({
        label: "XData University Benchmark",
        options: universityPresets.map((p) => ({ label: p.title, value: p.key })),
      });
    }
    if (effiPresets.length > 0) {
      groupedPresetOptions.push({
        label: "Effi-SQL Repair Examples",
        options: effiPresets.map((p) => ({ label: p.title, value: p.key })),
      });
    }

    const schemaLineCount = String(schemaText || "").split("\n").filter((line) => line.trim()).length;
    const schemaTableCount = (String(schemaText || "").match(/CREATE\s+TABLE/gi) || []).length;
    const schemaPreview = String(schemaText || "")
      .split("\n")
      .filter((line) => line.trim())
      .slice(0, 4)
      .join("\n");

    return e(
      "div",
      null,
      // Simplified Top Selector Row (Database, AI Model, Preset)
      e(
        "div",
        {
          style: {
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            flexWrap: "wrap",
            gap: 10,
            marginBottom: 16,
            paddingBottom: 12,
            borderBottom: "1px solid #e2e8f0",
          },
        },
        e(
          "div",
          { style: { display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" } },
          e(
            "div",
            { style: { display: "flex", alignItems: "center", gap: 6 } },
            e("span", { style: { fontWeight: 600, fontSize: "13px", color: "#0f172a" } }, "Database:"),
            e(Select, {
              loading: loadingPresets,
              value: dbId,
              onChange: handleDbChange,
              style: { width: 245 },
              options: (presetsPayload?.databases || [
                { id: "university", label: "university (XData Benchmark · PostgreSQL 16)" },
              ]).map((d) => ({ label: d.label, value: d.id })),
            })
          ),
          e(
            "div",
            { style: { display: "flex", alignItems: "center", gap: 6 } },
            e("span", { style: { fontWeight: 600, fontSize: "13px", color: "#0f172a" } }, "Model for live runs:"),
            e(Select, {
              loading: loadingPresets,
              value: selectedModel,
              onChange: setSelectedModel,
              style: { width: 255 },
              options: (presetsPayload?.models || [
                { id: "gemini-3.1-flash-lite", display_name: "Gemini 3.1 Flash-Lite", is_default: true },
              ]).map((m) => ({
                label: m.id,
                value: m.id,
              })),
            })
          ),
          e(
            "div",
            { style: { display: "flex", alignItems: "center", gap: 6 } },
            e(
              "span",
              { style: { fontSize: "12px", color: "#64748b" } },
              "Presets replay saved candidates and attempt LASSO checks. PostgreSQL timing requires a verified rewrite and an available database. Live custom rewrites require a key."
            )
          )
        ),
        e(
          "div",
          { style: { display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" } },
          e("span", { style: { fontWeight: 600, fontSize: "13px", color: "#0f172a" } }, "Preset:"),
          e(Select, {
            loading: loadingPresets,
            value: selectedPresetKey || undefined,
            onChange: applyPreset,
            style: { width: 370, maxWidth: "100%" },
            options: groupedPresetOptions,
            placeholder: "Select a preset query...",
          })
        )
      ),

      // Loaded Database Schema (collapsible: short preview by default)
      e(
        "div",
        { style: { marginBottom: 16 } },
        e(
          "div",
          { className: "ddl-header-row" },
          e(
            "div",
            { className: "ddl-heading-group" },
            e(
              "label",
              { style: { fontWeight: 700, fontSize: "13.5px", color: "#0f172a", margin: 0 } },
              `Database Schema (DDL): ${dbId}`
            ),
            e(
              "span",
              { className: "ddl-summary-chip" },
              `${schemaTableCount} table${schemaTableCount === 1 ? "" : "s"}`
            )
          ),
          e(
            "div",
            { className: "ddl-header-actions" },
            ddlExpanded
              ? e(
                  "div",
                  { className: "ddl-mode-switch", role: "group", "aria-label": "Schema view mode" },
                  e(
                    "button",
                    {
                      type: "button",
                      className: `ddl-mode-btn ${ddlViewMode === "er" ? "active" : ""}`,
                      onClick: () => setDdlViewMode("er"),
                    },
                    "ER Diagram"
                  ),
                  e(
                    "button",
                    {
                      type: "button",
                      className: `ddl-mode-btn ${ddlViewMode === "edit" ? "active" : ""}`,
                      onClick: () => setDdlViewMode("edit"),
                    },
                    "DDL View"
                  )
                )
              : null,
            e(
              "button",
              {
                type: "button",
                className: "ddl-expand-btn",
                onClick: () => setDdlExpanded((v) => !v),
                "aria-expanded": ddlExpanded,
              },
              ddlExpanded ? "Collapse" : "Expand DDL"
            )
          )
        ),
        ddlExpanded
          ? ddlViewMode === "er"
            ? e(SchemaErDiagram, { ddlText: schemaText, loading: loadingPresets })
            : e(
                "div",
                {
                  style: {
                    maxHeight: 320,
                    overflowY: "auto",
                    border: "1px solid #cbd5e1",
                    borderRadius: 8,
                    background: "#f8fafc",
                  },
                },
                schemaText
                  ? renderHighlightedSql(schemaText)
                  : e(
                      "div",
                      { style: { padding: "12px 14px", color: "#64748b", fontSize: "13px" } },
                      loadingPresets ? "Loading loaded database schema..." : "Schema DDL unavailable for selected database."
                    )
              )
          : e(
              "div",
              {
                className: "ddl-preview",
                onClick: () => setDdlExpanded(true),
                title: "Click to expand the full DDL",
              },
              schemaPreview
                ? renderHighlightedSql(schemaPreview)
                : e(
                    "div",
                    { style: { padding: "12px 14px", color: "#64748b", fontSize: "13px" } },
                    loadingPresets ? "Loading loaded database schema..." : "Schema DDL unavailable for selected database."
                  ),
              schemaLineCount > 2
                ? e(
                    "div",
                    { className: "ddl-preview-more" },
                    `… ${schemaLineCount - 4} more line${schemaLineCount - 4 === 1 ? "" : "s"}; click to expand`
                  )
                : null
            )
      ),

      // Slow SQL Query Input (Big Heading + Red Syntax/Compile Highlight)
      e(
        "div",
        { style: { marginBottom: 18 } },
        e(
          "h3",
          {
            style: {
              fontFamily: "var(--font-display)",
              fontSize: "20px",
              fontWeight: 700,
              color: "#0f172a",
              margin: "4px 0 8px 0",
              letterSpacing: "-0.01em",
            },
          },
          "Enter a slow query that you want to optimise"
        ),
        e(SqlCodeEditor, {
          rows: 5,
          value: baseSqlText,
          hasError: Boolean(sqlCompileError),
          onChange: (val) => {
            setBaseSqlText(val);
            if (sqlCompileError) setSqlCompileError(null);
          },
          placeholder: "Enter a slow query that you want to optimise...",
        }),
        sqlCompileError
          ? e(
              "div",
              { className: "sql-inline-error-box", role: "alert" },
              e("div", { className: "sql-inline-error-title" }, "SQL Syntax / Compilation Error"),
              e("pre", { className: "sql-inline-error-detail" }, sqlCompileError)
            )
          : null
      ),

      // Action Button Row
      e(
        "div",
        { style: { display: "flex", justifyContent: "center", gap: 12, alignItems: "center" } },
        e(
          Button,
          {
            type: "primary",
            size: "large",
            loading: running,
            onClick: () => handleRunWorkflow(),
            style: { padding: "0 30px", height: 42, fontSize: "14.5px" },
          },
          running ? `Running LASSO-Opt (${elapsedTickerSec}s)...` : "Optimize & Verify with LASSO-Opt"
        ),
        running
          ? e(
              Button,
              { danger: true, size: "large", onClick: handleStop, style: { height: 42 } },
              "Stop"
            )
          : null,
        e(
          Button,
          {
            size: "large",
            onClick: handleReset,
            style: { height: 42, padding: "0 20px", fontSize: "14px" },
          },
          "Reset"
        )
      ),

      workflowError
        ? e(Alert, {
            type: "error",
            showIcon: true,
            message: "LASSO-Opt Workflow Error",
            description: workflowError,
            style: { marginTop: 16 },
          })
        : null,

      e(
        Modal,
        {
          title: "Gemini API key required",
          open: apiKeyDialogOpen,
          okText: "Run custom query",
          cancelText: "Cancel",
          onCancel: () => setApiKeyDialogOpen(false),
          onOk: () => {
            const entered = apiKeyDraft.trim();
            if (!entered) return;
            setApiKey(entered);
            setApiKeyDialogOpen(false);
            handleRunWorkflow(entered);
          },
        },
        e("p", null, "Enter your Gemini API key. It is sent only with this request and is not stored."),
        e("input", {
          type: "password",
          autoFocus: true,
          value: apiKeyDraft,
          onChange: (event) => setApiKeyDraft(event.target.value),
          onKeyDown: (event) => {
            if (event.key === "Enter" && apiKeyDraft.trim()) {
              event.preventDefault();
            }
          },
          placeholder: "Paste your Gemini API key",
          style: { width: "100%", padding: "8px 10px", boxSizing: "border-box" },
        })
      ),

      // 5-Step Clickable Connected Workflow Tabs
      steps.length > 0 || running || finalSummary
        ? e(
            "div",
            { style: { marginTop: 22 } },
            e(LassoOptWorkflowTabs, {
              steps,
              running,
              finalSummary,
            })
          )
        : null
    );
  }

  function HomeApp() {
    const pagePath =
      typeof window !== "undefined"
        ? window.location.pathname.replace(/\/+$/, "") || "/"
        : "/";
    const isDedicatedDemoPage = pagePath === "/demo" || pagePath === "/demo.html";

    const initialIsDemoRoute =
      isDedicatedDemoPage ||
      (typeof window !== "undefined" &&
        (window.location.hash === "#lasso-opt" || window.location.hash === "#demo"));

    const initialMode =
      typeof window !== "undefined" && window.location.hash === "#lasso-opt"
        ? "lasso_opt"
        : "er";

    const [mode, setMode] = useState(initialMode);
    const [selectedSample, setSelectedSample] = useState(SAMPLE_EXAMPLES[0].key);
    const [schema, setSchema] = useState(SAMPLE_EXAMPLES[0].schema);
    const [erDdlMode, setErDdlMode] = useState("edit");
    const [ddlExpanded, setDdlExpanded] = useState(false);
    const [goldSql, setGoldSql] = useState(SAMPLE_EXAMPLES[0].gold_sql);
    const [predSql, setPredSql] = useState(SAMPLE_EXAMPLES[0].prediction_sql);

    const [loading, setLoading] = useState(false);
    const [errorMsg, setErrorMsg] = useState(null);
    const [trySqlErrorTarget, setTrySqlErrorTarget] = useState(null);
    const [resultData, setResultData] = useState(null);
    const [resultViewTab, setResultViewTab] = useState("lasso");
    const [runSeq, setRunSeq] = useState(0);

    const [erGeminiApiKey, setErGeminiApiKey] = useState("");
    const [showErApiKey, setShowErApiKey] = useState(false);
    const [baselineTimings, setBaselineTimings] = useState({});
    const [baselinesRunning, setBaselinesRunning] = useState(false);
    const baselineAbortRef = useRef(null);

    const cancelBaselineStream = () => {
      if (baselineAbortRef.current) {
        baselineAbortRef.current.abort();
        baselineAbortRef.current = null;
      }
      setBaselinesRunning(false);
    };

    useEffect(() => {
      return () => {
        if (baselineAbortRef.current) {
          baselineAbortRef.current.abort();
        }
      };
    }, []);

    const schemaText = String(schema || "");
    const schemaLines = schemaText.split("\n").filter((line) => line.trim());
    const schemaLineCount = schemaLines.length;
    const schemaTableCount = (schemaText.match(/CREATE\s+TABLE/gi) || []).length;
    const schemaPreview = schemaLines.slice(0, 4).join("\n");

    const trySectionRef = useRef(null);
    const goldSqlEditorRef = useRef(null);
    const predSqlEditorRef = useRef(null);

    const focusSqlEditor = (target) => {
      const editorEl = (target === "pred" ? predSqlEditorRef : goldSqlEditorRef).current;
      if (!editorEl) return;
      const scrollTarget = editorEl.closest(".sql-editor-wrap") || editorEl;
      if (scrollTarget && scrollTarget.scrollIntoView) {
        scrollTarget.scrollIntoView({ behavior: "smooth", block: "center" });
      }
      if (editorEl.focus) {
        editorEl.focus({ preventScroll: true });
        const end = editorEl.value.length;
        if (editorEl.setSelectionRange) {
          editorEl.setSelectionRange(end, end);
        }
      }
    };

    const handleSampleChange = (sampleKey) => {
      cancelBaselineStream();
      setBaselineTimings({});
      setSelectedSample(sampleKey);
      const found = SAMPLE_EXAMPLES.find((s) => s.key === sampleKey);
      if (found) {
        setSchema(found.schema);
        setGoldSql(found.gold_sql);
        setPredSql(found.prediction_sql);
        setResultData(null);
        setResultViewTab("lasso");
        setErrorMsg(null);
        setTrySqlErrorTarget(null);
      }
    };

    const startBaselineTimingStream = async (reqSchema, reqGoldSql, reqPredSql, reqApiKey) => {
      cancelBaselineStream();
      const controller = new AbortController();
      baselineAbortRef.current = controller;

      const trimmedKey = String(reqApiKey || "").trim();
      const initialMap = {};
      ER_BASELINE_SPECS.forEach((spec) => {
        if (spec.requiresKey && !trimmedKey) {
          initialMap[spec.id] = {
            tool: spec.id,
            label: spec.label,
            color: spec.color,
            status: "skipped",
            time_sec: null,
            reason: "Skipped (no Gemini API key provided)",
          };
        } else {
          initialMap[spec.id] = {
            tool: spec.id,
            label: spec.label,
            color: spec.color,
            status: "queued",
            time_sec: null,
          };
        }
      });
      setBaselineTimings(initialMap);
      setBaselinesRunning(true);

      const waitWithAbort = (delayMs) =>
        new Promise((resolve, reject) => {
          if (controller.signal.aborted) {
            const abortErr = new DOMException("Aborted", "AbortError");
            reject(abortErr);
            return;
          }
          const timer = setTimeout(() => {
            controller.signal.removeEventListener("abort", onAbort);
            resolve();
          }, delayMs);
          const onAbort = () => {
            clearTimeout(timer);
            reject(new DOMException("Aborted", "AbortError"));
          };
          controller.signal.addEventListener("abort", onAbort, { once: true });
        });

      try {
        const reqBody = JSON.stringify({
          schema: reqSchema,
          gold_sql: reqGoldSql,
          prediction_sql: reqPredSql,
          gemini_api_key: trimmedKey,
        });
        let res = null;
        for (let attempt = 0; attempt < 4; attempt += 1) {
          res = await fetch("/api/er/baselines/stream", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            signal: controller.signal,
            body: reqBody,
          });
          if (res.status !== 429 || attempt === 3) {
            break;
          }
          const retryHeader = Number(res.headers.get("Retry-After"));
          const retryMs = Number.isFinite(retryHeader) && retryHeader > 0 ? Math.min(retryHeader * 1000, 4000) : 1500;
          await waitWithAbort(retryMs);
        }

        if (!res || !res.ok || !res.body) {
          setBaselineTimings({});
          setBaselinesRunning(false);
          return;
        }

        const reader = res.body.getReader();
        const decoder = new TextDecoder("utf-8");
        let buffer = "";

        const handleEventFrame = (frame) => {
          if (!frame.trim()) return;
          let evName = "message";
          const dataLines = [];
          frame.split("\n").forEach((line) => {
            if (line.startsWith("event:")) {
              evName = line.slice(6).trim();
            } else if (line.startsWith("data:")) {
              dataLines.push(line.slice(5).trim());
            }
          });
          if (dataLines.length === 0) return;
          try {
            const payload = JSON.parse(dataLines.join("\n"));
            if ((evName === "baseline_start" || evName === "baseline_result") && payload.tool) {
              setBaselineTimings((prev) => ({
                ...prev,
                [payload.tool]: payload,
              }));
            } else if (evName === "baselines_complete" && Array.isArray(payload.tools)) {
              setBaselineTimings((prev) => {
                const next = { ...prev };
                payload.tools.forEach((t) => {
                  if (t && t.tool) next[t.tool] = t;
                });
                return next;
              });
            }
          } catch (_) {
            // Ignore malformed SSE chunk
          }
        };

        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const frames = buffer.split("\n\n");
          buffer = frames.pop() || "";
          frames.forEach(handleEventFrame);
        }
        if (buffer.trim()) {
          handleEventFrame(buffer);
        }
      } catch (err) {
        if (err.name !== "AbortError") {
          setBaselineTimings((prev) => {
            const cleaned = { ...prev };
            Object.keys(cleaned).forEach((k) => {
              if (cleaned[k]?.status === "running") {
                cleaned[k] = { ...cleaned[k], status: "error", reason: String(err.message || err) };
              }
            });
            return cleaned;
          });
        }
      } finally {
        if (baselineAbortRef.current === controller) {
          setBaselinesRunning(false);
        }
      }
    };

    const handleRunLasso = async () => {
      cancelBaselineStream();
      setBaselineTimings({});
      setRunSeq((n) => n + 1);
      setLoading(true);
      setErrorMsg(null);
      setTrySqlErrorTarget(null);
      try {
        const endpoint = mode === "er" ? "/api/er/refute" : "/api/try_lasso";
        const res = await fetch(endpoint, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            mode,
            schema,
            gold_sql: goldSql,
            prediction_sql: mode === "er" ? predSql : "",
            static_insert_sql: "",
          }),
        });
        if (res.ok) {
          const data = await res.json();
          if (data.error) {
            setErrorMsg(data.error);
            if (/syntax|parse|no such|column|table|near/i.test(data.error)) {
              setTrySqlErrorTarget(/prediction|candidate/i.test(data.error) ? "pred" : "gold");
            }
            setResultData(null);
          } else {
            setResultData(data);
            setResultViewTab("lasso");
            if (mode === "er") {
              startBaselineTimingStream(schema, goldSql, predSql, erGeminiApiKey);
            }
          }
          return;
        }
        if (res.status === 404 || res.status === 405) {
          setErrorMsg(
            "The hosted demo has no connected backend. Run ./run_demo.sh locally to execute queries."
          );
          setResultData(null);
          return;
        }
        const data = await res.json().catch(() => ({}));
        setErrorMsg(data.error || "Failed to execute LASSO.");
        setResultData(null);
      } catch (err) {
        setErrorMsg(String(err));
      } finally {
        setLoading(false);
      }
    };

    const handleScrollToTryOut = (ev) => {
      if (ev) ev.preventDefault();
      if (trySectionRef.current) {
        trySectionRef.current.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    };

    useEffect(() => {
      if (!isDedicatedDemoPage && initialIsDemoRoute && trySectionRef.current) {
        setTimeout(() => {
          if (trySectionRef.current) {
            trySectionRef.current.scrollIntoView({ behavior: "smooth", block: "start" });
          }
        }, 120);
      }
    }, []);

    const handlePaperClick = (ev) => {
      if (!PAPER_URL || PAPER_URL.trim() === "") {
        ev.preventDefault();
        message.info("Paper link will be available soon.");
      }
    };

    const kd = resultData?.killing_dataset;
    const otherDatasets = kd
      ? (resultData?.datasets || []).filter((d) => d.dataset_idx !== kd.dataset_idx)
      : resultData?.datasets || [];

    return e(
      ConfigProvider,
      {
        theme: {
          token: {
            colorPrimary: "#1d4ed8",
            borderRadius: 6,
            fontFamily: "var(--font-sans)",
            fontSize: 14,
          },
        },
      },
      e(
        "div",
        { className: "home-page-outer" },
        e(
          "main",
          {
            className: "home-wrapper",
            style: isDedicatedDemoPage ? { paddingTop: 22 } : undefined,
          },
          isDedicatedDemoPage
            ? e(
                "div",
                {
                  style: {
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    marginBottom: 18,
                  },
                },
                e(
                  "a",
                  {
                    href: "/",
                    className: "acad-btn",
                  },
                  "\u2190 Back to Home"
                )
              )
            : null,

          // 1. Academic Header (Home Page Only)
          !isDedicatedDemoPage
            ? e(
                "header",
                { className: "home-header" },
                e("h1", { className: "home-title" }, "LASSO"),
                e(
                  "p",
                  { className: "home-subtitle" },
                  "An ",
                  e("span", { className: "acro-letter" }, "L"),
                  "LM-",
                  e("span", { className: "acro-letter" }, "A"),
                  "gent ",
                  e("span", { className: "acro-letter" }, "S"),
                  "ynthesized ",
                  e("span", { className: "acro-letter" }, "S"),
                  "ystem for SQL Validati",
                  e("span", { className: "acro-letter" }, "O"),
                  "n"
                ),
                e(
                  "div",
                  { className: "home-actions" },
                  e(
                    "a",
                    {
                      href: REPO_URL,
                      target: "_blank",
                      rel: "noopener noreferrer",
                      className: "acad-btn",
                    },
                    e(GitHubIcon, { size: 16 }),
                    "GitHub Repository"
                  ),
                  e(
                    "a",
                    {
                      href: "/demo",
                      className: "acad-btn",
                    },
                    e(TryOutIcon, { size: 15 }),
                    "Interactive Demo"
                  ),
                  e(
                    "a",
                    {
                      href: "/results",
                      className: "acad-btn acad-btn-primary",
                    },
                    e(ResultsChartIcon, { size: 16 }),
                    "View Evaluation Results"
                  ),
                  e(
                    "a",
                    {
                      href: PAPER_URL,
                      target: "_blank",
                      rel: "noopener noreferrer",
                      className: "acad-btn",
                    },
                    e(PaperDocIcon, { size: 16 }),
                    "arXiv Preprint"
                  )
                )
              )
            : null,

          // Key Highlights Box (Home Page Only)
          !isDedicatedDemoPage
            ? e(
                "section",
                { className: "home-highlights-box" },
            e("h3", { className: "home-highlights-heading" }, "Key Highlights"),
            e(
              "ul",
              { className: "home-highlights-list" },
              e(
                "li",
                null,
                e("strong", { style: { color: "#0f172a" } }, "Test Data Generation"),
                " framework for catching errors in SQL queries. LASSO takes a database schema and a SQL query as input and generates multiple test datasets to expose subtle semantic bugs and edge cases. Designed to minimize the use of slow constraint solvers, LASSO prioritizes fast heuristics and deploys targeted ",
                e("strong", { style: { color: "#0f172a" } }, "attack strategies"),
                " to kill semantic mutations of SQL queries. It was developed using an ",
                e("strong", { style: { color: "#0f172a" } }, "LLM-based agentic coding"),
                " approach with structured workflows and regression tests to scale across a wide range of SQL features and query types."
              ),
              e(
                "li",
                null,
                "Contains a ",
                e("strong", { style: { color: "#0f172a" } }, "Unified Benchmark"),
                " combining queries from several benchmarks such as ",
                e("span", { className: "hl-name" }, "BIRD"),
                ", ",
                e("span", { className: "hl-name" }, "Cubes"),
                ", ",
                e("span", { className: "hl-name" }, "LeetCode"),
                ", ",
                e("span", { className: "hl-name" }, "Literature"),
                ", ",
                e("span", { className: "hl-name" }, "Calcite"),
                ", ",
                e("span", { className: "hl-name" }, "XData-BM"),
                ", ",
                e("span", { className: "hl-name" }, "TPC-H"),
                ", and ",
                e("span", { className: "hl-name" }, "LargeJoin"),
                ", along with internally developed benchmarks: ",
                e("span", { className: "hl-name" }, "LASSO-BM"),
                ", ",
                e("span", { className: "hl-name" }, "MM-BM"),
                " (Many Mutants Benchmark), ",
                e("span", { className: "hl-name" }, "MMO-BM"),
                " (Many Mutants Obfuscated Benchmark), and ",
                e("span", { className: "hl-name" }, "MMRO-BM"),
                " (Many Mutants Random-Obfuscated Benchmark)."
              ),
              e(
                "li",
                null,
                "Empirical evaluation against state-of-the-art tools including ",
                e("span", { className: "hl-name" }, "SpotIT"),
                ", ",
                e("span", { className: "hl-name" }, "Polygon"),
                ", ",
                e("span", { className: "hl-name" }, "ParSEval"),
                ", ",
                e("span", { className: "hl-name" }, "ParSEval-TDG"),
                ", ",
                e("span", { className: "hl-name" }, "SQLWitness"),
                ", ",
                e("span", { className: "hl-name" }, "XData"),
                ", ",
                e("span", { className: "hl-name" }, "XData-CC"),
                ", ",
                e("span", { className: "hl-name" }, "Gemini-ER"),
                ", and ",
                e("span", { className: "hl-name" }, "Gemini-TDG"),
                " demonstrates that LASSO outperforms the alternatives overall while taking significantly less execution time (",
                e(
                  "a",
                  {
                    href: "/results",
                    style: { fontWeight: 700, fontSize: "13.5px" },
                  },
                  "View Results \u2192"
                ),
                ")."
              ),
              e(
                "li",
                null,
                "All counterexamples from the evaluation results are available to inspect and reproduce in the repository on ",
                e(
                  "a",
                  {
                    href: LASSO_GOLD_CEX_URL,
                    target: "_blank",
                    rel: "noopener noreferrer",
                    style: { fontWeight: 600 },
                  },
                  "GitHub"
                ),
                ", and for inspecting ",
                e("strong", { style: { color: "#0f172a" } }, "LASSO-exclusive counterexamples"),
                " see ",
                e(
                  "a",
                  {
                    href: LASSO_EXCLUSIVE_CEX_URL,
                    target: "_blank",
                    rel: "noopener noreferrer",
                    style: { fontWeight: 600 },
                  },
                  "GitHub"
                ),
                "."
              )
            )
              )
            : null,

          // Overall Benchmark Suite Side-by-Side Bar Charts (Home Page Only)
          !isDedicatedDemoPage ? e(OverallBenchmarkChartsBox) : null,

          // 2. Demo Section with Prominent Connected 3-Tab Header
          e(
            "section",
            { id: "try-lasso", ref: trySectionRef },
            e(
              "div",
              { className: "tryout-section-header" },
              e("h2", { className: "tryout-section-title" }, "Demo"),
              e(
                "p",
                { className: "tryout-section-subtitle" },
                "Refute SQL query equivalence, synthesize targeted test databases, or optimize slow SQL queries with live LASSO verification."
              )
            ),

            // Connected 3-Column Custom Tab Header
            e(
              "div",
              { className: "tryout-tabs-header", role: "tablist" },
              e(
                "button",
                {
                  type: "button",
                  role: "tab",
                  "aria-selected": mode === "tdg",
                  className: `tryout-tab-btn ${mode === "tdg" ? "active" : ""}`,
                  onClick: () => {
                    cancelBaselineStream();
                    setBaselineTimings({});
                    setMode("tdg");
                    setResultData(null);
                    setErrorMsg(null);
                  },
                },
                "Test Your Query"
              ),
              e(
                "button",
                {
                  type: "button",
                  role: "tab",
                  "aria-selected": mode === "er",
                  className: `tryout-tab-btn ${mode === "er" ? "active" : ""}`,
                  onClick: () => {
                    cancelBaselineStream();
                    setBaselineTimings({});
                    setMode("er");
                    setResultData(null);
                    setErrorMsg(null);
                  },
                },
                "Equivalence Refutation"
              ),
              e(
                "button",
                {
                  type: "button",
                  role: "tab",
                  "aria-selected": mode === "lasso_opt",
                  className: `tryout-tab-btn ${mode === "lasso_opt" ? "active" : ""}`,
                  onClick: () => {
                    cancelBaselineStream();
                    setBaselineTimings({});
                    setMode("lasso_opt");
                    setResultData(null);
                    setErrorMsg(null);
                  },
                },
                "LASSO-Opt"
              )
            ),

            // Connected Tab Panel Body
            e(
              "div",
              { className: "tryout-tab-panel" },
              mode === "lasso_opt"
                ? e(LassoOptPanel)
                : e(
                    "div",
                    null,
                    // Preset Example Selector Row (+ Top-Right Gemini API Key Box in ER mode only)
                    mode === "er"
                      ? e(
                          "div",
                          { className: "er-top-controls-bar" },
                          e(
                            "div",
                            { className: "er-top-left-group" },
                            e(
                              "span",
                              { style: { fontSize: "13.5px", color: "#334155", fontWeight: 500 } },
                              "Synthesizes targeted databases to refute equivalence between Reference and Candidate SQL queries."
                            ),
                            e(
                              "div",
                              { style: { display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" } },
                              e("span", { style: { fontWeight: 600, fontSize: "13px", color: "#0f172a" } }, "Preset Example:"),
                              e(Select, {
                                value: selectedSample,
                                onChange: handleSampleChange,
                                style: { width: 360, maxWidth: "100%" },
                                options: SAMPLE_EXAMPLES.map((s) => ({ label: s.label, value: s.key })),
                              })
                            )
                          ),
                          e(
                            "div",
                            { className: `er-apikey-corner-box ${erGeminiApiKey.trim() ? "has-key" : ""}` },
                            e(
                              "div",
                              { className: "er-apikey-label-row" },
                              e("span", null, "Gemini API Key (for Gemini-ER)"),
                              e(
                                "span",
                                { className: `er-apikey-status-pill ${erGeminiApiKey.trim() ? "is-active" : ""}` },
                                erGeminiApiKey.trim() ? "Key Set" : "Optional"
                              )
                            ),
                            e(
                              "div",
                              { className: "er-apikey-input-wrap" },
                              e("input", {
                                type: showErApiKey ? "text" : "password",
                                className: "er-apikey-input",
                                value: erGeminiApiKey,
                                onChange: (ev) => setErGeminiApiKey(ev.target.value),
                                placeholder: "Enter key, or leave blank to skip",
                                autoComplete: "off",
                                spellCheck: false,
                                "aria-label": "Gemini API Key for Gemini-ER evaluation",
                              }),
                              erGeminiApiKey
                                ? e(
                                    "button",
                                    {
                                      type: "button",
                                      className: "er-apikey-icon-btn",
                                      onClick: () => setShowErApiKey((v) => !v),
                                      title: showErApiKey ? "Hide API key" : "Show API key",
                                    },
                                    showErApiKey ? "Hide" : "Show"
                                  )
                                : null,
                              erGeminiApiKey
                                ? e(
                                    "button",
                                    {
                                      type: "button",
                                      className: "er-apikey-icon-btn",
                                      onClick: () => setErGeminiApiKey(""),
                                      title: "Clear API key",
                                    },
                                    "\u00D7"
                                  )
                                : null
                            )
                          )
                        )
                      : e(
                          "div",
                          {
                            style: {
                              display: "flex",
                              justifyContent: "space-between",
                              alignItems: "center",
                              flexWrap: "wrap",
                              gap: 10,
                              marginBottom: 16,
                              paddingBottom: 12,
                              borderBottom: "1px solid #e2e8f0",
                            },
                          },
                          e(
                            "span",
                            { style: { fontSize: "13.5px", color: "#334155", fontWeight: 500 } },
                            "Synthesizes a suite of targeted test databases from a single SQL query and schema."
                          ),
                          e(
                            "div",
                            { style: { display: "flex", alignItems: "center", gap: 8 } },
                            e("span", { style: { fontWeight: 600, fontSize: "13px", color: "#0f172a" } }, "Preset Example:"),
                            e(Select, {
                              value: selectedSample,
                              onChange: handleSampleChange,
                              style: { width: 350 },
                              options: SAMPLE_EXAMPLES.map((s) => ({ label: s.label, value: s.key })),
                            })
                          )
                        ),

                    // Database Schema Input (collapsible: short preview by default)
                    e(
                      "div",
                      { style: { marginBottom: 16 } },
                      e(
                        "div",
                        { className: "ddl-header-row" },
                        e(
                          "div",
                          { className: "ddl-heading-group" },
                          e(
                            "label",
                            { style: { fontWeight: 700, fontSize: "13.5px", color: "#0f172a", margin: 0 } },
                            "Database Schema (DDL)"
                          ),
                          e(
                            "span",
                            { className: "ddl-summary-chip" },
                            `${schemaTableCount} table${schemaTableCount === 1 ? "" : "s"}`
                          )
                        ),
                        e(
                          "div",
                          { className: "ddl-header-actions" },
                          ddlExpanded
                            ? e(
                                "div",
                                { className: "ddl-mode-switch", role: "group", "aria-label": "Schema view mode" },
                                e(
                                  "button",
                                  {
                                    type: "button",
                                    className: `ddl-mode-btn ${erDdlMode === "er" ? "active" : ""}`,
                                    onClick: () => setErDdlMode("er"),
                                  },
                                  "ER Diagram"
                                ),
                                e(
                                  "button",
                                  {
                                    type: "button",
                                    className: `ddl-mode-btn ${erDdlMode === "edit" ? "active" : ""}`,
                                    onClick: () => setErDdlMode("edit"),
                                  },
                                  "Edit Mode"
                                )
                              )
                            : null,
                          e(
                            "button",
                            {
                              type: "button",
                              className: "ddl-expand-btn",
                              onClick: () => setDdlExpanded((v) => !v),
                              "aria-expanded": ddlExpanded,
                            },
                            ddlExpanded ? "Collapse" : "Expand DDL"
                          )
                        )
                      ),
                      ddlExpanded
                        ? erDdlMode === "er"
                          ? e(SchemaErDiagram, { ddlText: schema })
                          : e(SqlCodeEditor, {
                              rows: 10,
                              value: schema,
                              onChange: setSchema,
                              placeholder: "CREATE TABLE ...",
                            })
                        : e(
                            "div",
                            {
                              className: "ddl-preview",
                              onClick: () => setDdlExpanded(true),
                              title: "Click to expand the full DDL",
                            },
                            schemaPreview
                              ? renderHighlightedSql(schemaPreview)
                              : e(
                                  "div",
                                  { style: { padding: "12px 14px", color: "#64748b", fontSize: "13px" } },
                                  "No schema loaded."
                                ),
                            schemaLineCount > 2
                              ? e(
                                  "div",
                                  { className: "ddl-preview-more" },
                                  `… ${schemaLineCount - 4} more line${schemaLineCount - 4 === 1 ? "" : "s"}; click to expand`
                                )
                              : null
                          )
                    ),

                    // SQL Query Input(s) (Live SQL Highlighting)
                    mode === "er"
                      ? e(
                          "div",
                          { className: "chart-pair-grid", style: { marginBottom: 18 } },
                          e(
                            "div",
                            null,
                            e(
                              "label",
                              { style: { display: "block", fontWeight: 700, fontSize: "13.5px", marginBottom: 6, color: "#0f172a" } },
                              "Reference (Gold) SQL Query"
                            ),
                            e(SqlCodeEditor, {
                              rows: 4,
                              value: goldSql,
                              textareaRef: goldSqlEditorRef,
                              hasError: trySqlErrorTarget === "gold",
                              onChange: (v) => {
                                setGoldSql(v);
                                if (trySqlErrorTarget === "gold") {
                                  setTrySqlErrorTarget(null);
                                  setErrorMsg(null);
                                }
                              },
                              placeholder: "SELECT ...",
                            })
                          ),
                          e(
                            "div",
                            null,
                            e(
                              "label",
                              { style: { display: "block", fontWeight: 700, fontSize: "13.5px", marginBottom: 6, color: "#1d4ed8" } },
                              "Candidate (Prediction) SQL Query"
                            ),
                            e(SqlCodeEditor, {
                              rows: 4,
                              value: predSql,
                              textareaRef: predSqlEditorRef,
                              hasError: trySqlErrorTarget === "pred",
                              onChange: (v) => {
                                setPredSql(v);
                                if (trySqlErrorTarget === "pred") {
                                  setTrySqlErrorTarget(null);
                                  setErrorMsg(null);
                                }
                              },
                              placeholder: "SELECT ...",
                            })
                          )
                        )
                      : e(
                          "div",
                          { style: { marginBottom: 18 } },
                          e(
                            "label",
                            { style: { display: "block", fontWeight: 700, fontSize: "13.5px", marginBottom: 6, color: "#0f172a" } },
                            "SQL Query"
                          ),
                          e(SqlCodeEditor, {
                            rows: 4,
                            value: goldSql,
                            textareaRef: goldSqlEditorRef,
                            hasError: trySqlErrorTarget === "gold",
                            onChange: (v) => {
                              setGoldSql(v);
                              if (trySqlErrorTarget === "gold") {
                                setTrySqlErrorTarget(null);
                                setErrorMsg(null);
                              }
                            },
                            placeholder: "SELECT ...",
                          })
                        ),

                    e(
                      "div",
                      { style: { display: "flex", justifyContent: "center", gap: 12, alignItems: "center" } },
                      e(
                        Button,
                        {
                          type: "primary",
                          size: "large",
                          loading,
                          onClick: handleRunLasso,
                          style: { padding: "0 28px", height: 40, fontSize: "14.5px" },
                        },
                        mode === "er" ? "Run Equivalence Refutation" : "Generate Test Datasets"
                      ),
                      e(
                        Button,
                        {
                          size: "large",
                          onClick: () => {
                            cancelBaselineStream();
                            setBaselineTimings({});
                            setErGeminiApiKey("");
                            const ex0 = SAMPLE_EXAMPLES[0];
                            setSelectedSample(ex0.key);
                            setSchema(ex0.schema);
                            setGoldSql(ex0.gold_sql);
                            setPredSql(ex0.prediction_sql);
                            setResultData(null);
                            setErrorMsg(null);
                          },
                          style: { height: 40, padding: "0 20px", fontSize: "14px" },
                        },
                        "Reset"
                      )
                    )
                  )
            ),

            mode !== "lasso_opt" && errorMsg
              ? e(Alert, {
                  type: "error",
                  showIcon: true,
                  message: "Execution Error",
                  description: errorMsg,
                  style: { marginBottom: 20 },
                })
              : null,

            // Results Display (for ER and TDG tabs: Unified Left/Right Split View)
            mode !== "lasso_opt" && resultData
              ? e(
                  "div",
                  null,
                  resultData.mode === "er"
                    ? (() => {
                        const dsList = resultData.datasets || [];
                        const diffCount = dsList.filter(isAttackDiff).length;
                        const staticDataset = resultData.static_dataset || null;
                        const staticStatus = String(staticDataset?.status || "");
                        const staticMissed = !!staticDataset && staticStatus.startsWith("EQ");
                        return e(
                          "div",
                          null,
                          e(
                            "div",
                            { className: "result-view-tabs-row" },
                            e(
                              "div",
                              { className: "result-view-tabs", role: "tablist", "aria-label": "Equivalence result views" },
                              e(
                                "button",
                                {
                                  type: "button",
                                  role: "tab",
                                  "aria-selected": resultViewTab === "static",
                                  className: `result-view-tab ${resultViewTab === "static" ? "active" : ""}`,
                                  onClick: () => setResultViewTab("static"),
                                },
                                "Static Database",
                                staticMissed && diffCount > 0
                                  ? e("span", { className: "result-view-missed-chip" }, "Missed")
                                  : null
                              ),
                              e(
                                "button",
                                {
                                  type: "button",
                                  role: "tab",
                                  "aria-selected": resultViewTab === "lasso",
                                  className: `result-view-tab ${resultViewTab === "lasso" ? "active" : ""}`,
                                  onClick: () => setResultViewTab("lasso"),
                                },
                                "LASSO Test Datasets"
                              )
                            )
                          ),
                          resultViewTab === "static"
                            ? e(StaticDatasetView, {
                                dataset: staticDataset,
                                refLabel: "Reference Query Output",
                                candLabel: "Candidate Query Output",
                                showCandidate: mode === "er",
                              })
                            : e(
                                "div",
                                null,
                                e(
                                  "div",
                                  {
                                    className: diffCount > 0 ? "neq-refuted-banner" : "er-matched-banner",
                                    style: { marginBottom: 14, padding: "12px 16px" },
                                  },
                                  e(
                                    "div",
                                    {
                                      style: {
                                        display: "flex",
                                        justifyContent: "space-between",
                                        alignItems: "center",
                                        flexWrap: "wrap",
                                        gap: 8,
                                      },
                                    },
                                    e(
                                      Space,
                                      { size: 8, wrap: true },
                                      diffCount > 0
                                        ? e(
                                            Tag,
                                            { color: "#dc2626", style: { fontSize: "12.5px", fontWeight: 700, padding: "2px 10px", margin: 0 } },
                                            `Equivalence Refuted (${resultData.verdict})`
                                          )
                                        : e(
                                            Tag,
                                            { color: "#059669", style: { fontSize: "12.5px", fontWeight: 700, padding: "2px 10px", margin: 0 } },
                                            `No Counterexample Found (${resultData.verdict})`
                                          ),
                                      e(
                                        "span",
                                        { style: { fontWeight: 700, color: "#0f172a", fontSize: "14px" } },
                                        diffCount > 0
                                          ? `${diffCount} of ${dsList.length} attack datasets exposed different query outputs`
                                          : `Tested ${dsList.length} attack datasets: both queries produced identical outputs`
                                      )
                                    ),
                                    e(
                                      "span",
                                      { className: "code-font", style: { color: "#475569", fontSize: "12px", fontWeight: 600 } },
                                      resultData.lasso_datagen_ms !== undefined && resultData.lasso_cc_datagen_ms !== undefined
                                        ? `LASSO: ${resultData.lasso_datagen_ms} ms · LASSO-CC: ${resultData.lasso_cc_datagen_ms} ms`
                                        : `${resultData.elapsed_ms} ms`
                                    )
                                  )
                                ),
                                e(AttackInspectorSplitView, {
                                  key: `er-${runSeq}`,
                                  datasets: dsList,
                                  mode: "er",
                                  refLabel: "Reference Query Output",
                                  candLabel: "Candidate Query Output",
                                  onRequestEdit: () => focusSqlEditor("pred"),
                                })
                              ),
                          e(
                            "div",
                            { style: { marginTop: 12 } },
                            e(ErToolTimingChartBox, {
                              lassoElapsedMs: resultData.lasso_datagen_ms ?? resultData.datagen_ms ?? resultData.elapsed_ms,
                              lassoVerdict: resultData.lasso_verdict ?? resultData.verdict,
                              lassoCcElapsedMs: resultData.lasso_cc_datagen_ms ?? resultData.elapsed_ms,
                              lassoCcVerdict: resultData.lasso_cc_verdict ?? resultData.verdict,
                              predElapsedMs: resultData.pred_datagen_ms ?? null,
                              baselineTimings,
                              baselinesRunning,
                            })
                          )
                        );
                      })()
                    : e(
                        "div",
                        null,
                        e(
                          "div",
                          {
                            className: "er-matched-banner",
                            style: { marginBottom: 14, padding: "12px 16px" },
                          },
                          e(
                            "div",
                            { style: { display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 } },
                            e(
                              Space,
                              { size: 8, wrap: true },
                              e(Tag, { color: "#1d4ed8", style: { fontSize: "12.5px", fontWeight: 700, padding: "2px 10px", margin: 0 } }, "Test Suite Generated"),
                              e(
                                "span",
                                { style: { fontWeight: 700, color: "#0f172a", fontSize: "14px" } },
                                `${resultData.num_datasets} targeted attack datasets synthesized`
                              )
                            ),
                            e("span", { className: "code-font", style: { color: "#475569", fontSize: "12.5px", fontWeight: 600 } }, `${resultData.elapsed_ms} ms`)
                          )
                        ),
                        e(AttackInspectorSplitView, {
                          key: `tdg-${runSeq}`,
                          datasets: resultData.datasets || [],
                          mode: "tdg",
                          refLabel: "Query Execution Output",
                          onRequestEdit: () => focusSqlEditor("gold"),
                        })
                      )
                )
              : null
          ),

          // 3. Authors at the Bottom of the Page (Home Page Only)
          !isDedicatedDemoPage
            ? e(
                "footer",
                { className: "home-footer-authors" },
                e(
                  "div",
                  { style: { fontSize: "11.5px", textTransform: "uppercase", letterSpacing: "0.08em", color: "#64748b", fontWeight: 700 } },
                  "Authors"
                ),
                e(
                  "div",
                  { className: "authors-row" },
                  e(
                    "div",
                    { className: "author-card-bottom" },
                    e("div", { className: "name" }, "Shreyas Jadhav"),
                    e("div", { className: "affil" }, "Indian Institute of Technology Bombay"),
                    e("div", { className: "email" }, "shreyasj@cse.iitb.ac.in")
                  ),
                  e(
                    "div",
                    { className: "author-card-bottom" },
                    e("div", { className: "name" }, "S. Sudarshan"),
                    e("div", { className: "affil" }, "Indian Institute of Technology Bombay"),
                    e("div", { className: "email" }, "sudarsha@cse.iitb.ac.in")
                  )
                )
              )
            : null
        )
      )
    );
  }

  const rootEl = document.getElementById("home-root");
  if (rootEl) {
    const root = ReactDOM.createRoot(rootEl);
    root.render(e(HomeApp));
  }
})();
