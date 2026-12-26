/** @odoo-module **/
/* Chart definitions of the advanced analysis: each builder returns a card with its title,
 * how to read it, the Chart.js configuration and the table view of the same data. */

// Validated palette (CVD-safe for 3 slots, all pairs) + reserved status colors
export const C = {
    blue: "#2a78d6",
    orange: "#eb6834",
    aqua: "#1baf7a",
    critical: "#d03b3b",
    warning: "#fab219",
    good: "#0ca30c",
    ink: "#0b0b0b",
    ink2: "#52514e",
    muted: "#898781",
    grid: "#e1e0d9",
    axis: "#c3c2b7",
    surface: "#fcfcfb",
};

export function alpha(hex, a) {
    const n = parseInt(hex.slice(1), 16);
    return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`;
}

const nf = new Intl.NumberFormat("es-CO", { maximumFractionDigits: 2 });
const nf0 = new Intl.NumberFormat("es-CO", { maximumFractionDigits: 0 });
export const fmt = (v, d = 2) =>
    v === null || v === undefined || Number.isNaN(v) ? "—" : d === 0 ? nf0.format(v) : nf.format(v);
const MONTHS = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"];
const monthLabel = (iso) => {
    const [y, m] = iso.split("-");
    return `${MONTHS[parseInt(m, 10) - 1]} ${y.slice(2)}`;
};

/* Reference lines (vertical on x, horizontal on y) with a label, and shaded x ranges. */
export const refLinesPlugin = {
    id: "dpRefLines",
    afterDatasetsDraw(chart, _args, opts) {
        const { ctx, chartArea, scales } = chart;
        if (!opts) {
            return;
        }
        ctx.save();
        ctx.font = "11px system-ui, -apple-system, 'Segoe UI', sans-serif";
        for (const line of opts.x || []) {
            const x = scales.x.getPixelForValue(line.value);
            if (x < chartArea.left || x > chartArea.right) {
                continue;
            }
            ctx.strokeStyle = line.color || C.ink2;
            ctx.lineWidth = line.width || 1.5;
            ctx.setLineDash([]);
            ctx.beginPath();
            ctx.moveTo(x, chartArea.top);
            ctx.lineTo(x, chartArea.bottom);
            ctx.stroke();
            if (line.label) {
                ctx.fillStyle = C.ink2;
                ctx.textAlign = line.align || "left";
                ctx.fillText(line.label, x + (line.align === "right" ? -4 : 4), chartArea.top + 12 + (line.offset || 0));
            }
        }
        for (const line of opts.y || []) {
            const y = scales.y.getPixelForValue(line.value);
            if (y < chartArea.top || y > chartArea.bottom) {
                continue;
            }
            ctx.strokeStyle = line.color || C.ink2;
            ctx.lineWidth = line.width || 1.5;
            ctx.beginPath();
            ctx.moveTo(chartArea.left, y);
            ctx.lineTo(chartArea.right, y);
            ctx.stroke();
            if (line.label) {
                ctx.fillStyle = C.ink2;
                ctx.textAlign = "right";
                ctx.fillText(line.label, chartArea.right - 4, y - 4);
            }
        }
        ctx.restore();
    },
};

function baseOptions({ xType = "category", yTitle = "", xTitle = "", legend = true, stacked = false } = {}) {
    const axis = (title) => ({
        grid: { color: C.grid, drawTicks: false },
        border: { color: C.axis },
        ticks: { color: C.muted, padding: 6, font: { size: 11 } },
        title: title ? { display: true, text: title, color: C.ink2, font: { size: 11 } } : { display: false },
    });
    return {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
            legend: {
                display: legend,
                position: "top",
                align: "start",
                labels: { color: C.ink2, boxWidth: 12, boxHeight: 12, usePointStyle: true, font: { size: 11 } },
            },
            tooltip: {
                backgroundColor: "#ffffff",
                titleColor: C.ink,
                bodyColor: C.ink2,
                borderColor: "rgba(11,11,11,0.10)",
                borderWidth: 1,
                padding: 10,
                callbacks: {
                    label: (ctx) => {
                        const v = ctx.parsed.y;
                        return v === null || v === undefined ? null : `${ctx.dataset.label}: ${fmt(v)}`;
                    },
                },
            },
        },
        scales: {
            x: { ...axis(xTitle), type: xType, stacked, grid: { display: false } },
            y: { ...axis(yTitle), beginAtZero: true, stacked },
        },
    };
}

const line = (label, data, color, extra = {}) => ({
    type: "line",
    label,
    data,
    borderColor: color,
    backgroundColor: color,
    borderWidth: 2,
    pointRadius: 0,
    pointHoverRadius: 5,
    tension: 0.25,
    spanGaps: false,
    ...extra,
});

const bars = (label, data, color, extra = {}) => ({
    type: "bar",
    label,
    data,
    backgroundColor: color,
    borderRadius: 4,
    borderSkipped: "start",
    borderColor: C.surface,
    borderWidth: { top: 0, left: 1, right: 1, bottom: 0 },
    ...extra,
});

// ── Producto ────────────────────────────────────────────────────────────────

export function productCards(data) {
    const cards = [];
    const h = data.item;
    const tl = data.timeline;
    // 1. Forecast with the confidence band
    {
        const labels = [...tl.history.map((p) => p.date), ...tl.forecast.map((p) => p.date)];
        const n = tl.history.length;
        const pad = (arr, before) => (before ? [...Array(n).fill(null), ...arr] : [...arr, ...Array(tl.forecast.length).fill(null)]);
        const clean = pad(tl.history.map((p) => p.clean), false);
        const outliers = pad(tl.history.map((p) => (p.outlier ? p.raw : null)), false);
        // the plan starts from the last real point so the line is continuous
        const plan = [...Array(Math.max(n - 1, 0)).fill(null), n ? tl.history[n - 1].clean : null, ...tl.forecast.map((p) => p.plan)];
        const low = pad(tl.forecast.map((p) => p.low), true);
        const high = pad(tl.forecast.map((p) => p.high), true);
        const config = {
            data: {
                labels: labels.map(monthLabel),
                datasets: [
                    line(`Rango ${fmt(tl.interval, 0)} % (bajo)`, low, "transparent", { pointRadius: 0, tension: 0.25 }),
                    line(`Rango ${fmt(tl.interval, 0)} %`, high, alpha(C.orange, 0.35), {
                        fill: "-1", backgroundColor: alpha(C.orange, 0.14), borderWidth: 1,
                    }),
                    line("Demanda depurada", clean, C.blue),
                    line("Plan", plan, C.orange, { borderDash: [], pointRadius: 0 }),
                    line("Atípico (original)", outliers, C.critical, {
                        showLine: false, pointRadius: 5, pointStyle: "triangle", pointBorderColor: C.surface, pointBorderWidth: 2,
                    }),
                ],
            },
            options: baseOptions({ yTitle: h.uom }),
        };
        config.options.plugins.legend.labels.filter = (item) => !item.text.includes("(bajo)");
        cards.push({
            id: "fan",
            wide: true,
            title: "Pronóstico con banda de confianza",
            help: `Historia depurada y plan. La banda muestra dónde caerá la demanda real con ${fmt(tl.interval, 0)} % de probabilidad; se ensancha hacia el futuro porque la incertidumbre crece con cada periodo. Los triángulos son los atípicos, en su valor original.`,
            config,
            table: {
                headers: ["Periodo", "Depurada", "Original", "Bajo", "Plan", "Alto"],
                rows: [
                    ...tl.history.map((p) => [monthLabel(p.date), fmt(p.clean), fmt(p.raw), "", "", ""]),
                    ...tl.forecast.map((p) => [monthLabel(p.date), "", "", fmt(p.low), fmt(p.plan), fmt(p.high)]),
                ],
            },
        });
    }
    // 2. Control chart
    {
        const c = data.control;
        const config = {
            data: {
                labels: c.points.map((p) => monthLabel(p.date)),
                datasets: [
                    line("Demanda depurada", c.points.map((p) => p.value), C.blue, { pointRadius: 3, tension: 0 }),
                    line("Fuera de control (original)", c.points.map((p) => (p.raw > c.ucl || p.raw < c.lcl ? p.raw : null)), C.critical, {
                        showLine: false, pointRadius: 6, pointStyle: "rectRot", pointBorderColor: C.surface, pointBorderWidth: 2,
                    }),
                ],
            },
            options: baseOptions({ yTitle: h.uom }),
        };
        config.options.plugins.dpRefLines = {
            y: [
                { value: c.center, label: `μ ${fmt(c.center)}`, color: C.ink2 },
                { value: c.uwl, label: "+2σ", color: C.warning },
                { value: c.lwl, label: "−2σ", color: C.warning },
                { value: c.ucl, label: "LCS +3σ", color: C.critical },
                { value: c.lcl, label: "LCI −3σ", color: C.critical },
            ],
        };
        config.options.scales.y.suggestedMax = c.ucl * 1.05;
        cards.push({
            id: "control",
            title: "Gráfico de control (Shewhart)",
            help: `¿La demanda es estable? Con una distribución normal, el 99,7 % de los periodos cae entre los límites de control (μ ± 3σ). Fuera de ellos: ${c.beyond} periodo(s), en rojo. Rachas de 8 periodos seguidos al mismo lado de la media (cambio de nivel): ${c.runs}.`,
            config,
            stats: [
                ["Media μ", fmt(c.center)],
                ["Límite superior", fmt(c.ucl)],
                ["Fuera de control", fmt(c.beyond, 0)],
                ["Rachas de 8", fmt(c.runs, 0)],
            ],
            table: {
                headers: ["Periodo", "Depurada", "Original", "Estado"],
                rows: c.points.map((p) => [monthLabel(p.date), fmt(p.value), fmt(p.raw), p.raw > c.ucl || p.raw < c.lcl ? "Fuera de control" : ""]),
            },
        });
    }
    // 3. Gauss bell of the demand
    {
        const g = data.gauss;
        const m = g.moments || {};
        const verdict = m.normal_p === undefined ? "Pocos datos para la prueba." : m.normal_p > 0.05
            ? `Compatible con una normal (Jarque-Bera p = ${fmt(m.normal_p, 2)}): el stock de seguridad por nivel de servicio es confiable.`
            : `No parece normal (Jarque-Bera p = ${fmt(m.normal_p, 3)}): revise los atípicos o use días de cobertura / un nivel de servicio mayor.`;
        const config = {
            data: {
                datasets: [
                    bars("Periodos (histograma)", g.bins.map((b) => ({ x: b.x, y: b.count })), alpha(C.blue, 0.55), {
                        barPercentage: 1, categoryPercentage: 1, grouped: false,
                    }),
                    line("Curva normal N(μ, σ)", g.curve, C.orange, { parsing: true, tension: 0.4 }),
                ],
            },
            options: baseOptions({ xType: "linear", yTitle: "Periodos", xTitle: `Demanda por periodo (${h.uom})` }),
        };
        config.options.scales.y.ticks.precision = 0;
        config.options.interaction = { mode: "nearest", intersect: false, axis: "x" };
        config.options.plugins.dpRefLines = {
            x: [
                { value: g.mean, label: "μ", color: C.ink2 },
                { value: g.mean - g.std, label: "−1σ", color: C.muted, width: 1 },
                { value: g.mean + g.std, label: "+1σ", color: C.muted, width: 1 },
                { value: g.mean - 2 * g.std, label: "−2σ", color: C.muted, width: 1, offset: 14 },
                { value: g.mean + 2 * g.std, label: "+2σ", color: C.muted, width: 1, offset: 14 },
            ],
        };
        cards.push({
            id: "gauss",
            title: "Campana de Gauss de la demanda",
            help: `Cuántos periodos vendieron cada cantidad (barras) frente a la campana normal con la misma media y desviación. ${verdict}`,
            config,
            stats: [
                ["Dentro de ±1σ", `${fmt(m.within_1, 1)} % (normal 68,3 %)`],
                ["Dentro de ±2σ", `${fmt(m.within_2, 1)} % (normal 95,4 %)`],
                ["Asimetría", `${fmt(m.skew)} ${Math.abs(m.skew || 0) < 0.5 ? "(simétrica)" : m.skew > 0 ? "(cola a la derecha: picos)" : "(cola a la izquierda)"}`],
                ["Curtosis", `${fmt(m.kurtosis)} ${(m.kurtosis || 0) > 1 ? "(colas pesadas)" : ""}`],
            ],
            table: {
                headers: ["Desde", "Hasta", "Periodos"],
                rows: g.bins.map((b) => [fmt(b.start), fmt(b.end), fmt(b.count, 0)]),
            },
        });
    }
    // 4. Demand during the lead time and the safety stock
    {
        const L = data.lead_demand;
        if (L.curve && L.curve.length) {
            const covered = L.curve.map((p) => ({ x: p.x, y: p.x <= L.rop ? p.y : null }));
            const tail = L.curve.map((p) => ({ x: p.x, y: p.x >= L.rop ? p.y : null }));
            const config = {
                data: {
                    datasets: [
                        line(`Cubierto: ${fmt(L.service, 1)} %`, covered, C.blue, { fill: "origin", backgroundColor: alpha(C.blue, 0.18), tension: 0.4 }),
                        line(`Riesgo de quiebre: ${fmt(L.stockout, 1)} %`, tail, C.critical, { fill: "origin", backgroundColor: alpha(C.critical, 0.22), tension: 0.4 }),
                    ],
                },
                options: baseOptions({ xType: "linear", yTitle: "Densidad de probabilidad", xTitle: `Demanda durante el lead time (${h.uom})` }),
            };
            config.options.scales.y.ticks.display = false;
            config.options.interaction = { mode: "nearest", intersect: false, axis: "x" };
            config.options.plugins.tooltip.callbacks.label = (ctx) => `${ctx.dataset.label} · demanda ${fmt(ctx.parsed.x)}`;
            config.options.plugins.dpRefLines = {
                x: [
                    { value: L.mean, label: `μ demanda en LT ${fmt(L.mean)}`, color: C.ink2, align: "right" },
                    { value: L.rop, label: `Punto de reorden ${fmt(L.rop)}  (SS ${fmt(L.safety_stock)})`, color: C.ink },
                ],
            };
            cards.push({
                id: "leadDemand",
                title: "Demanda durante el lead time y stock de seguridad",
                help: `Mientras llega un pedido, la demanda sigue una normal con media d·LT = ${fmt(L.mean)} y desviación √(LT·σd² + d²·σLT²) = ${fmt(L.std)}. El stock de seguridad corre el punto de reorden ${fmt(L.z)} desviaciones (Z) a la derecha: el área azul es la probabilidad de no quedarse sin stock en un ciclo.`,
                config,
                stats: [
                    ["Nivel de servicio (ciclo)", `${fmt(L.service, 1)} %`],
                    ["Probabilidad de quiebre", `${fmt(L.stockout, 2)} %`],
                    ["Faltante esperado por ciclo", `${fmt(L.expected_shortage)} ${h.uom}`],
                    ["Fill rate estimado", `${fmt(L.fill_rate, 1)} %`],
                ],
                table: {
                    headers: ["Demanda en LT", "Densidad"],
                    rows: L.curve.filter((_p, i) => i % 6 === 0).map((p) => [fmt(p.x), p.y.toExponential(3)]),
                },
            });
        }
    }
    // 5. Lead time distribution
    {
        const T = data.leadtime;
        if (T.samples && T.samples.length) {
            const config = {
                data: {
                    datasets: [
                        bars("Entregas (histograma)", T.bins.map((b) => ({ x: b.x, y: b.count })), alpha(C.blue, 0.55), {
                            barPercentage: 1, categoryPercentage: 1, grouped: false,
                        }),
                        line("Curva normal", T.curve, C.orange, { tension: 0.4 }),
                    ],
                },
                options: baseOptions({ xType: "linear", yTitle: "Entregas", xTitle: "Días" }),
            };
            config.options.scales.y.ticks.precision = 0;
            config.options.interaction = { mode: "nearest", intersect: false, axis: "x" };
            config.options.plugins.dpRefLines = {
                x: [
                    { value: T.theoretical, label: `Teórico ${fmt(T.theoretical, 1)}`, color: C.warning, align: "right" },
                    { value: T.mean, label: `Promedio ${fmt(T.mean, 1)}`, color: C.ink2, offset: 14 },
                    { value: T.used, label: `Usado ${fmt(T.used, 1)}`, color: C.ink, offset: 28 },
                ],
            };
            config.options.scales.x.suggestedMin = Math.min(T.theoretical || 0, ...T.samples) * 0.9;
            cards.push({
                id: "leadtime",
                title: "Distribución del lead time real",
                help: `${T.kind}${T.partner ? " · " + T.partner : ""}: cada entrega medida frente a lo prometido. Si las barras están a la derecha del teórico el proveedor se demora; la dispersión (σ = ${fmt(T.std, 1)} días) es la que agranda el stock de seguridad.`,
                config,
                stats: [
                    ["Promedio real", `${fmt(T.mean, 1)} días`],
                    ["Teórico", `${fmt(T.theoretical, 1)} días`],
                    ["P80 / P90", `${fmt(T.p80, 1)} / ${fmt(T.p90, 1)} días`],
                    ["Desviación", `${fmt(T.std, 1)} días`],
                ],
                table: { headers: ["Medición", "Días"], rows: T.samples.map((s, i) => [String(i + 1), fmt(s, 1)]) },
            });
        }
    }
    // 6-7. Errors: one-step-ahead errors, tracking signal, and their distribution
    {
        const B = data.backtest;
        if (B && B.steps && B.steps.length) {
            const config = {
                data: {
                    labels: B.steps.map((s) => monthLabel(s.date)),
                    datasets: [
                        bars("Sobreestimó (+)", B.steps.map((s) => (s.error >= 0 ? s.error : null)), C.orange, { grouped: false }),
                        bars("Subestimó (−)", B.steps.map((s) => (s.error < 0 ? s.error : null)), C.blue, { grouped: false, borderSkipped: "end" }),
                    ],
                },
                options: baseOptions({ yTitle: `Error (${h.uom})` }),
            };
            config.options.scales.y.beginAtZero = false;
            config.options.plugins.dpRefLines = { y: [{ value: 0, color: C.axis, width: 1 }] };
            cards.push({
                id: "errors",
                title: "Errores del pronóstico a un periodo",
                help: "En cada periodo, lo que el método habría pronosticado con la historia anterior menos lo que se vendió. Errores de un solo lado por varios periodos indican sesgo.",
                config,
                stats: [
                    ["Error promedio (sesgo)", fmt(B.error_mean)],
                    ["Desviación del error", fmt(B.error_std)],
                    ["WAPE validación", `${fmt(B.metrics.wape, 1)} %`],
                    ["Sesgo validación", `${fmt(B.metrics.bias, 1)} %`],
                ],
                table: {
                    headers: ["Periodo", "Real", "Pronóstico", "Error"],
                    rows: B.steps.map((s) => [monthLabel(s.date), fmt(s.actual), fmt(s.forecast), fmt(s.error)]),
                },
            });
            const ts = {
                data: {
                    labels: B.tracking.map((s) => monthLabel(s.date)),
                    datasets: [line("Señal de rastreo", B.tracking.map((s) => s.signal), C.blue, { pointRadius: 3, tension: 0 })],
                },
                options: baseOptions({ legend: false, yTitle: "Errores acumulados / MAD" }),
            };
            ts.options.scales.y.beginAtZero = false;
            ts.options.scales.y.suggestedMin = -5;
            ts.options.scales.y.suggestedMax = 5;
            ts.options.plugins.dpRefLines = {
                y: [
                    { value: 4, label: "+4: sobreestima", color: C.critical },
                    { value: -4, label: "−4: subestima", color: C.critical },
                    { value: 0, color: C.axis, width: 1 },
                ],
            };
            cards.push({
                id: "tracking",
                title: "Señal de rastreo (tracking signal)",
                help: "Suma de errores dividida por el error absoluto medio. Mientras se mantenga entre −4 y +4 el método está bien calibrado; si cruza un límite, el pronóstico se sesgó y conviene revisar el método o la historia.",
                config: ts,
                table: { headers: ["Periodo", "Señal"], rows: B.tracking.map((s) => [monthLabel(s.date), fmt(s.signal)]) },
            });
            if (B.error_bins.length > 1) {
                const ed = {
                    data: {
                        datasets: [
                            bars("Errores (histograma)", B.error_bins.map((b) => ({ x: b.x, y: b.count })), alpha(C.blue, 0.55), {
                                barPercentage: 1, categoryPercentage: 1, grouped: false,
                            }),
                            line("Curva normal del error", B.error_curve, C.orange, { tension: 0.4 }),
                        ],
                    },
                    options: baseOptions({ xType: "linear", yTitle: "Periodos", xTitle: `Error (${h.uom})` }),
                };
                ed.options.scales.y.ticks.precision = 0;
                ed.options.interaction = { mode: "nearest", intersect: false, axis: "x" };
                ed.options.plugins.dpRefLines = { x: [{ value: 0, label: "Sin error", color: C.ink2 }, { value: B.error_mean, label: "Sesgo", color: C.orange, offset: 14 }] };
                cards.push({
                    id: "errorDist",
                    title: "Distribución del error",
                    help: "Un buen pronóstico deja errores centrados en cero y en forma de campana. Si la campana está corrida, hay sesgo; si es ancha, la banda de confianza y el stock de seguridad crecen.",
                    config: ed,
                    table: { headers: ["Desde", "Hasta", "Periodos"], rows: B.error_bins.map((b) => [fmt(b.start), fmt(b.end), fmt(b.count, 0)]) },
                });
            }
        }
    }
    // 8-9. Seasonality
    {
        const S = data.seasonality;
        if (S && S.index) {
            const config = {
                data: { labels: MONTHS, datasets: [bars("Índice estacional", S.index.map((v) => (v === null ? null : v)), C.blue)] },
                options: baseOptions({ legend: false, yTitle: "Índice (100 = mes promedio)" }),
            };
            config.options.plugins.dpRefLines = { y: [{ value: 100, label: "Promedio = 100", color: C.ink2 }] };
            cards.push({
                id: "season",
                title: "Índice estacional por mes",
                help: "Cuánto vende cada mes frente al mes promedio. 130 = el mes vende 30 % más de lo normal. Planee la producción y las compras antes de los meses altos.",
                config,
                table: { headers: ["Mes", "Índice"], rows: MONTHS.map((m, i) => [m, fmt(S.index[i], 1)]) },
            });
            const colors = [C.aqua, C.orange, C.blue];
            const years = S.years.slice(-3);
            const yoy = {
                data: {
                    labels: MONTHS,
                    datasets: years.map((y, i) => line(String(y.year), y.values, colors[colors.length - years.length + i], { pointRadius: 3, tension: 0.2 })),
                },
                options: baseOptions({ yTitle: h.uom }),
            };
            cards.push({
                id: "yoy",
                title: "Año contra año",
                help: "Cada año sobre los mismos meses: si las curvas tienen la misma forma la estacionalidad es estable; la distancia vertical entre años es el crecimiento.",
                config: yoy,
                table: {
                    headers: ["Mes", ...years.map((y) => String(y.year))],
                    rows: MONTHS.map((m, i) => [m, ...years.map((y) => fmt(y.values[i]))]),
                },
            });
        }
    }
    // 10-11. Decomposition
    {
        const D = data.decomposition;
        if (D && D.trend) {
            const labels = D.dates.map(monthLabel);
            const trend = {
                data: { labels, datasets: [line("Demanda depurada", D.values, alpha(C.blue, 0.45), { borderWidth: 1.5 }), line("Tendencia", D.trend, C.orange)] },
                options: baseOptions({ yTitle: h.uom }),
            };
            cards.push({
                id: "trend",
                title: "Descomposición: tendencia",
                help: "La tendencia es el promedio móvil centrado de un año: quita la estacionalidad y el ruido y deja ver si el producto crece o cae.",
                config: trend,
                table: { headers: ["Periodo", "Demanda", "Tendencia"], rows: D.dates.map((d, i) => [monthLabel(d), fmt(D.values[i]), fmt(D.trend[i])]) },
            });
            const comp = {
                data: {
                    labels,
                    datasets: [
                        line("Componente estacional", D.seasonal, C.blue, { tension: 0.3 }),
                        bars("Residuo (ruido)", D.residual, alpha(C.orange, 0.6)),
                    ],
                },
                options: baseOptions({ yTitle: h.uom }),
            };
            comp.options.scales.y.beginAtZero = false;
            comp.options.plugins.dpRefLines = { y: [{ value: 0, color: C.axis, width: 1 }] };
            cards.push({
                id: "seasonal",
                title: "Descomposición: estacionalidad y ruido",
                help: `Demanda = tendencia + estacionalidad + residuo. Fuerza de la estacionalidad: ${D.seasonal_strength === null ? "—" : fmt(D.seasonal_strength, 0) + " %"} (más de 60 % = un método estacional es clave). Un residuo grande y sin patrón es demanda que ningún método puede anticipar.`,
                config: comp,
                table: { headers: ["Periodo", "Estacional", "Residuo"], rows: D.dates.map((d, i) => [monthLabel(d), fmt(D.seasonal[i]), fmt(D.residual[i])]) },
            });
        }
    }
    // 12. Method ranking
    if (data.ranking.length) {
        const config = {
            data: {
                labels: data.ranking.map((r) => r.label),
                datasets: [bars("WAPE %", data.ranking.map((r) => r.wape), data.ranking.map((r) => (r.chosen ? C.blue : C.axis)), { borderSkipped: "start" })],
            },
            options: baseOptions({ legend: false, yTitle: "" }),
        };
        config.options.indexAxis = "y";
        config.options.scales.x.type = "linear";
        config.options.scales.y.type = "category";
        config.options.scales.x.beginAtZero = true;
        config.options.scales.x.title = { display: true, text: "WAPE % (menor es mejor)", color: C.ink2, font: { size: 11 } };
        config.options.scales.x.grid = { color: C.grid };
        config.options.scales.y.grid = { display: false };
        config.options.scales.y.ticks.color = C.ink2;
        cards.push({
            id: "ranking",
            title: "Ranking de métodos",
            help: `Error de cada método al pronosticar los periodos de validación. En azul, el elegido: ${h.method}.`,
            config,
            height: Math.max(220, data.ranking.length * 28 + 60),
            table: { headers: ["Método", "WAPE %", "MAPE %", "Sesgo %"], rows: data.ranking.map((r) => [r.label + (r.chosen ? " ✔" : ""), fmt(r.wape), fmt(r.mape), fmt(r.bias)]) },
        });
    }
    // 13-14. Monte Carlo
    {
        const M = data.montecarlo;
        if (M && M.periods) {
            const labels = M.periods.map((p) => monthLabel(p.date));
            const config = {
                data: {
                    labels,
                    datasets: [
                        line("P10", M.periods.map((p) => p.p10), "transparent"),
                        line("Rango P10–P90", M.periods.map((p) => p.p90), alpha(C.blue, 0.35), { fill: "-1", backgroundColor: alpha(C.blue, 0.16), borderWidth: 1 }),
                        line("Stock esperado (P50)", M.periods.map((p) => p.p50), C.blue, { pointRadius: 3 }),
                    ],
                },
                options: baseOptions({ yTitle: `Stock al cierre (${h.uom})` }),
            };
            config.options.plugins.legend.labels.filter = (item) => item.text !== "P10";
            config.options.plugins.dpRefLines = {
                y: [
                    { value: M.min, label: `Mínimo ${fmt(M.min)}`, color: C.ink2 },
                    { value: M.safety_stock, label: `Stock de seguridad ${fmt(M.safety_stock)}`, color: C.warning },
                ],
            };
            cards.push({
                id: "montecarlo",
                wide: true,
                title: `Simulación Monte Carlo del inventario (${fmt(M.runs, 0)} escenarios)`,
                help: `Se simulan ${fmt(M.runs, 0)} futuros posibles, día por día, con demanda aleatoria (normal alrededor del plan) y lead time aleatorio (normal con la media y desviación reales), reponiendo con la política mín/máx (${fmt(M.min)} / ${fmt(M.max)}) desde el stock actual (${fmt(M.start)}). La banda muestra el stock al cierre de cada periodo en 8 de cada 10 escenarios. Fill rate simulado: ${fmt(M.fill_rate, 1)} %.`,
                config,
                table: {
                    headers: ["Periodo", "Plan", "P10", "P50", "P90", "Prob. quiebre %"],
                    rows: M.periods.map((p) => [monthLabel(p.date), fmt(p.plan), fmt(p.p10), fmt(p.p50), fmt(p.p90), fmt(p.stockout, 1)]),
                },
            });
            const so = {
                data: { labels, datasets: [bars("Probabilidad de quiebre", M.periods.map((p) => p.stockout), C.critical)] },
                options: baseOptions({ legend: false, yTitle: "% de escenarios con quiebre" }),
            };
            so.options.scales.y.suggestedMax = 10;
            so.options.plugins.tooltip.callbacks.label = (ctx) => `Probabilidad de quiebre: ${fmt(ctx.parsed.y, 1)} %`;
            cards.push({
                id: "stockout",
                title: "Probabilidad de quiebre por periodo",
                help: "Porcentaje de escenarios simulados con al menos un día sin stock en el periodo. Barras altas en meses de temporada piden subir el nivel de servicio o adelantar compras.",
                config: so,
                table: { headers: ["Periodo", "Prob. quiebre %"], rows: M.periods.map((p) => [monthLabel(p.date), fmt(p.stockout, 1)]) },
            });
        }
    }
    return cards;
}

// ── Portafolio ──────────────────────────────────────────────────────────────

export function portfolioCards(data) {
    const cards = [];
    const classColor = { A: C.blue, B: C.orange, C: C.aqua };
    if (!data.rows.length) {
        return cards;
    }
    {
        const config = {
            data: {
                datasets: [
                    line("Valor acumulado %", [{ x: 0, y: 0 }, ...data.rows.map((r) => ({ x: r.share_items, y: r.cumulative }))], C.blue, {
                        pointRadius: 3, tension: 0, pointBackgroundColor: [C.surface, ...data.rows.map((r) => classColor[r.abc])],
                        pointBorderColor: [C.blue, ...data.rows.map((r) => classColor[r.abc])],
                    }),
                ],
            },
            options: baseOptions({ xType: "linear", legend: false, yTitle: "% del valor vendido", xTitle: "% de los productos" }),
        };
        config.options.scales.x.max = 100;
        config.options.scales.y.max = 100;
        config.options.interaction = { mode: "nearest", intersect: false, axis: "x" };
        config.options.plugins.tooltip.callbacks.title = (items) => {
            const r = data.rows[items[0].dataIndex - 1];
            return r ? `${r.name} (${r.abc})` : "";
        };
        config.options.plugins.tooltip.callbacks.label = (ctx) => `Acumulado ${fmt(ctx.parsed.y, 1)} % del valor · ${fmt(ctx.parsed.x, 1)} % de los productos`;
        config.options.plugins.dpRefLines = {
            y: [
                { value: data.a_cut, label: `Corte A ${fmt(data.a_cut, 0)} %`, color: C.ink2 },
                { value: data.b_cut, label: `Corte B ${fmt(data.b_cut, 0)} %`, color: C.muted },
            ],
        };
        cards.push({
            id: "pareto",
            title: "Curva de Pareto (ABC)",
            help: "Productos ordenados de mayor a menor valor vendido en los últimos 12 meses. Normalmente pocos productos (clase A, puntos azules) hacen la mayor parte del valor: ahí se concentra el esfuerzo de planeación.",
            config,
            table: { headers: ["Producto", "Clase", "Valor", "Acumulado %"], rows: data.rows.map((r) => [r.name, r.abc, fmt(r.value, 0), fmt(r.cumulative, 1)]) },
        });
    }
    {
        const config = {
            data: {
                datasets: ["A", "B", "C"].map((cls) => ({
                    type: "bubble",
                    label: `Clase ${cls}`,
                    data: data.rows.filter((r) => r.abc === cls && r.value > 0).map((r) => ({ x: r.value, y: r.cv, r: 7, name: r.name, xyz: r.xyz })),
                    backgroundColor: alpha(classColor[cls], 0.75),
                    borderColor: C.surface,
                    borderWidth: 2,
                })),
            },
            options: baseOptions({ xType: "logarithmic", yTitle: "Coeficiente de variación (σ / μ)", xTitle: "Valor vendido 12 meses (escala logarítmica)" }),
        };
        const positive = data.rows.map((r) => r.value).filter((v) => v > 0);
        const compact = new Intl.NumberFormat("es-CO", { notation: "compact", maximumFractionDigits: 1 });
        config.options.scales.x.min = positive.length ? Math.pow(10, Math.floor(Math.log10(Math.min(...positive)))) : 1;
        config.options.scales.x.grid = { color: C.grid };
        config.options.scales.x.ticks.autoSkip = false;
        config.options.scales.x.ticks.maxRotation = 0;
        config.options.scales.x.ticks.callback = (value) => (Number.isInteger(Math.log10(value)) ? compact.format(value) : "");
        config.options.interaction = { mode: "nearest", intersect: true };
        config.options.plugins.tooltip.callbacks.label = (ctx) => `${ctx.raw.name} · ${ctx.dataset.label}${ctx.raw.xyz} · CV ${fmt(ctx.raw.y)} · valor ${fmt(ctx.raw.x, 0)}`;
        config.options.plugins.dpRefLines = {
            y: [
                { value: data.x_cut, label: `X ≤ ${fmt(data.x_cut)}`, color: C.ink2 },
                { value: data.y_cut, label: `Y ≤ ${fmt(data.y_cut)}`, color: C.muted },
            ],
        };
        cards.push({
            id: "abcxyz",
            title: "Matriz ABC / XYZ",
            help: "Cada burbuja es un producto con ventas: a la derecha más valor, arriba más variable. Abajo a la derecha (AX) se pronostica bien y conviene MRP por pronóstico; arriba a la izquierda (CZ) conviene un mín/máx simple.",
            config,
            table: { headers: ["Producto", "Segmento", "Valor", "CV"], rows: data.rows.map((r) => [r.name, r.abc + r.xyz, fmt(r.value, 0), fmt(r.cv)]) },
        });
    }
    for (const [id, title, help, pairs] of [
        ["methods", "Métodos elegidos", "Cuántos productos usan cada método. Muchos productos con promedio móvil suelen indicar poca historia.", data.methods],
        ["patterns", "Patrones de demanda", "Estable, errática, intermitente o irregular (Syntetos-Boylan): define qué métodos se prueban en cada producto.", data.patterns],
    ]) {
        const config = {
            data: { labels: pairs.map((p) => p[0]), datasets: [bars("Productos", pairs.map((p) => p[1]), C.blue, { maxBarThickness: 26 })] },
            options: baseOptions({ legend: false }),
        };
        config.options.indexAxis = "y";
        config.options.scales.x.type = "linear";
        config.options.scales.y.type = "category";
        config.options.scales.x.beginAtZero = true;
        config.options.scales.x.grid = { color: C.grid };
        config.options.scales.x.ticks.precision = 0;
        config.options.scales.y.grid = { display: false };
        config.options.scales.y.ticks.color = C.ink2;
        cards.push({ id, title, help, config, height: Math.max(200, pairs.length * 30 + 60), table: { headers: ["", "Productos"], rows: pairs.map((p) => [p[0], String(p[1])]) } });
    }
    return cards;
}
