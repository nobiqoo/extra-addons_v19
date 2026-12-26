import { _t } from "@web/core/l10n/translation";

import { GfChart } from "../../components/gf_chart";
import { radarOption } from "../../components/gf_chart_options";
import { MUTED_TEXT, SERIES_COLORS, fmtNumber, isNumber } from "../../components/gf_format";
import { GfTabBase } from "./gf_tab_base";

/** Balanced Scorecard: score per perspective (radar) and indicators. */
export class GfTabBsc extends GfTabBase {
    static template = "agente_financiero.GfTabBsc";
    static components = { GfChart };

    build(props) {
        const perspectives = (props.data.bsc && props.data.bsc.perspectives) || [];
        this.option = null;
        if (perspectives.length) {
            this.option = radarOption({
                indicators: perspectives.map((p) => ({ name: p.name, max: 100 })),
                series: [
                    { name: _t("Meta"), value: perspectives.map(() => 100), color: MUTED_TEXT, dashed: true },
                    {
                        name: _t("Real"),
                        value: perspectives.map((p) => (isNumber(p.score) ? p.score : 0)),
                        color: SERIES_COLORS[0],
                    },
                ],
                unit: "number",
            });
        }
    }

    get perspectives() {
        return (this.data.bsc && this.data.bsc.perspectives) || [];
    }

    scoreText(score) {
        return isNumber(score) ? `${fmtNumber(score, 0)} / 100` : _t("Sin datos");
    }

    perspectiveZone(score) {
        if (!isNumber(score)) {
            return "sin_dato";
        }
        return score >= 70 ? "sana" : score >= 40 ? "atencion" : "riesgo";
    }
}
