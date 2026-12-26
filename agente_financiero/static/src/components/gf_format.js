/**
 * Formatting helpers of the Agente Financiero (Colombian format: 1.234.567,89).
 */
import { _t } from "@web/core/l10n/translation";

export const ZONE_COLORS = {
    sana: "#28a745",
    atencion: "#f0ad4e",
    riesgo: "#dc3545",
    sin_dato: "#adb5bd",
};

export const ZONE_ICONS = {
    sana: "fa-check-circle",
    atencion: "fa-exclamation-circle",
    riesgo: "fa-times-circle",
    sin_dato: "fa-question-circle",
};

/** Fixed categorical order (CVD validated), never cycled by rank. */
export const SERIES_COLORS = [
    "#2a78d6",
    "#eb6834",
    "#1baf7a",
    "#eda100",
    "#e87ba4",
    "#008300",
    "#4a3aa7",
    "#e34948",
];

export const TOTAL_COLOR = "#2a78d6";
export const MUTED_TEXT = "#6c757d";
export const GRID_LINE = "rgba(128, 128, 128, 0.18)";

export function zoneLabel(zone) {
    switch (zone) {
        case "sana":
            return _t("Sana");
        case "atencion":
            return _t("Atención");
        case "riesgo":
            return _t("Riesgo");
        default:
            return _t("Sin dato");
    }
}

export function zoneColor(zone) {
    return ZONE_COLORS[zone] || ZONE_COLORS.sin_dato;
}

export function zoneIcon(zone) {
    return ZONE_ICONS[zone] || ZONE_ICONS.sin_dato;
}

export function isNumber(value) {
    return typeof value === "number" && Number.isFinite(value);
}

/** 1234567.891 -> "1.234.567,89" */
export function fmtNumber(value, decimals = 0) {
    if (!isNumber(value)) {
        return "—";
    }
    const fixed = Math.abs(value).toFixed(decimals);
    const [intPart, decPart] = fixed.split(".");
    const grouped = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
    const negative = value < 0 && Number(fixed) !== 0;
    return `${negative ? "-" : ""}${grouped}${decPart ? "," + decPart : ""}`;
}

/** Money; short=true gives "$ 12,3 M" / "$ 1,2 mil M" like the engine. */
export function fmtMoney(value, symbol = "$", short = true) {
    if (!isNumber(value)) {
        return "—";
    }
    const sign = value < 0 ? "-" : "";
    const abs = Math.abs(value);
    if (short && abs >= 1e9) {
        return `${sign}${symbol} ${fmtNumber(abs / 1e9, 1)} mil M`;
    }
    if (short && abs >= 1e6) {
        return `${sign}${symbol} ${fmtNumber(abs / 1e6, 1)} M`;
    }
    return `${sign}${symbol} ${fmtNumber(abs, 0)}`;
}

/** Same rules as fmt_value of the engine. */
export function fmtValue(value, unit, symbol = "$", short = true) {
    if (!isNumber(value)) {
        return "—";
    }
    switch (unit) {
        case "pct":
            return `${fmtNumber(value, 1)} %`;
        case "days":
            return _t("%s días", fmtNumber(value, 0));
        case "ratio":
            return _t("%s veces", fmtNumber(value, 2));
        case "currency":
            return fmtMoney(value, symbol, short);
        default:
            return fmtNumber(value, Math.abs(value) >= 100 ? 0 : 2);
    }
}

/** Compact axis labels: "$ 12 M", "45 %", "1,5", "30 d". */
export function fmtAxis(value, unit, symbol = "$") {
    if (!isNumber(value)) {
        return "";
    }
    const abs = Math.abs(value);
    const sign = value < 0 ? "-" : "";
    switch (unit) {
        case "currency": {
            if (abs >= 1e9) {
                return `${sign}${symbol} ${fmtNumber(abs / 1e9, abs % 1e9 ? 1 : 0)} mil M`;
            }
            if (abs >= 1e6) {
                return `${sign}${symbol} ${fmtNumber(abs / 1e6, abs % 1e6 ? 1 : 0)} M`;
            }
            if (abs >= 1e3) {
                return `${sign}${symbol} ${fmtNumber(abs / 1e3, 0)} mil`;
            }
            return `${sign}${symbol} ${fmtNumber(abs, 0)}`;
        }
        case "pct":
            return `${fmtNumber(value, abs < 10 && abs % 1 ? 1 : 0)} %`;
        case "days":
            return `${fmtNumber(value, 0)} d`;
        case "ratio":
            return fmtNumber(value, abs < 10 ? 1 : 0);
        default:
            if (abs >= 1e6) {
                return `${fmtNumber(value / 1e6, 1)} M`;
            }
            return fmtNumber(value, abs < 10 && abs % 1 ? 1 : 0);
    }
}

/** "+3,2 %" for variations. */
export function fmtDeltaPct(value) {
    if (!isNumber(value)) {
        return "";
    }
    return `${value > 0 ? "+" : ""}${fmtNumber(value, 1)} %`;
}

/** Glossary definitions whose term appears in the text. */
export function glossaryFor(text, glossary) {
    if (!text || !glossary) {
        return "";
    }
    const lower = text.toLowerCase();
    return Object.entries(glossary)
        .filter(([term]) => term && lower.includes(term))
        .map(([term, definition]) => `${term.charAt(0).toUpperCase()}${term.slice(1)}: ${definition}`)
        .join("\n\n");
}
