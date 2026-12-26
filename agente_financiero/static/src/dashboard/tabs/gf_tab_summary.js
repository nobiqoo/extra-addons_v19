import { _t } from "@web/core/l10n/translation";

import { GfChart } from "../../components/gf_chart";
import { healthGaugeOption } from "../../components/gf_chart_options";
import { fmtNumber, isNumber } from "../../components/gf_format";
import { GfKpiCard } from "../gf_kpi_card";
import { GfTabBase } from "./gf_tab_base";

const HEADLINE_CODES = ["margen_neto", "razon_corriente", "ebitda", "dias_cartera", "endeudamiento", "ciclo_caja"];

export class GfTabSummary extends GfTabBase {
    static template = "agente_financiero.GfTabSummary";
    static components = { GfChart, GfKpiCard };

    build(props) {
        const health = props.data.health || {};
        this.healthOption = healthGaugeOption(health.score);
        const byCode = Object.fromEntries((props.data.kpis || []).map((k) => [k.code, k]));
        this.headline = HEADLINE_CODES.map((code) => byCode[code]).filter(Boolean);
    }

    get health() {
        return this.data.health || { score: null, zone: "sin_dato", categories: [] };
    }

    get categories() {
        return this.health.categories || [];
    }

    get recommendations() {
        return this.data.recommendations || [];
    }

    get alerts() {
        return this.data.alerts || [];
    }

    get questions() {
        return this.data.suggested_questions || [];
    }

    get healthText() {
        return isNumber(this.health.score) ? fmtNumber(this.health.score, 0) : "—";
    }

    get healthAria() {
        return _t("Puntaje de salud financiera: %s de 100", this.healthText);
    }

    scoreText(score) {
        return isNumber(score) ? fmtNumber(score, 0) : "—";
    }

    barStyle(category) {
        const width = isNumber(category.score) ? Math.max(3, Math.min(100, category.score)) : 0;
        return `width: ${width}%; background-color: ${this.zoneColor(category.zone)};`;
    }

    /** Share of the category in the score, whatever the scale of the configured weights. */
    weightText(weight) {
        const total = this.categories.reduce((acc, c) => acc + (isNumber(c.weight) ? c.weight : 0), 0);
        return isNumber(weight) && total ? `${fmtNumber((weight / total) * 100, 0)} %` : "";
    }
}
