import { _t } from "@web/core/l10n/translation";

import { GfKpiCard } from "../gf_kpi_card";
import { GfTabBase } from "./gf_tab_base";

const ZONE_ORDER = ["riesgo", "atencion", "sana", "sin_dato"];

/** All the indicators, grouped by category, with their traffic light. */
export class GfTabIndicators extends GfTabBase {
    static template = "agente_financiero.GfTabIndicators";
    static components = { GfKpiCard };

    build(props) {
        const kpis = props.data.kpis || [];
        const categories = props.data.categories || [];
        const known = new Set(categories.map((c) => c.code));
        const groups = categories
            .map((c) => ({ code: c.code, name: c.name, kpis: kpis.filter((k) => k.category === c.code) }))
            .filter((g) => g.kpis.length);
        const others = kpis.filter((k) => !known.has(k.category));
        if (others.length) {
            groups.push({ code: "otros", name: _t("Otros indicadores"), kpis: others });
        }
        for (const group of groups) {
            group.counts = ZONE_ORDER.map((zone) => ({
                zone,
                count: group.kpis.filter((k) => (k.zone || "sin_dato") === zone).length,
            })).filter((c) => c.count);
        }
        this.groups = groups;
    }
}
