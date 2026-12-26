import { Component, markRaw, onWillStart, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { deserializeDateTime, formatDateTime } from "@web/core/l10n/dates";
import { registry } from "@web/core/registry";
import { KeepLast } from "@web/core/utils/concurrency";
import { useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";

import { GfKpiDetailDialog } from "./gf_kpi_detail_dialog";
import { GfTabBsc } from "./tabs/gf_tab_bsc";
import { GfTabCash } from "./tabs/gf_tab_cash";
import { GfTabDiagnosis } from "./tabs/gf_tab_diagnosis";
import { GfTabIndicators } from "./tabs/gf_tab_indicators";
import { GfTabInventory } from "./tabs/gf_tab_inventory";
import { GfTabResults } from "./tabs/gf_tab_results";
import { GfTabSummary } from "./tabs/gf_tab_summary";

/** Accounting concept opened by "Ver detalle contable" for each KPI code. */
const KPI_DRILL_CONCEPT = {
    margen_bruto: "utilidad_bruta",
    margen_operacional: "utilidad_operacional",
    margen_ebitda: "ebitda",
    ebitda: "ebitda",
    margen_neto: "utilidad_neta",
    roa: "utilidad_neta",
    roe: "utilidad_neta",
    razon_corriente: "CAJA",
    prueba_acida: "CAJA",
    capital_trabajo: "CAJA",
    dias_cartera: "CARTERA",
    dias_inventario: "INVENTARIOS",
    rotacion_inventario: "INVENTARIOS",
    dias_proveedores: "PROVEEDORES",
    endeudamiento: "OBLIG_FIN",
    apalancamiento: "OBLIG_FIN",
    deuda_ebitda: "OBLIG_FIN",
    cobertura_intereses: "gastos_fin",
};

export function drillConceptForKpi(code) {
    return KPI_DRILL_CONCEPT[code] || "utilidad_neta";
}

export class GfDashboard extends Component {
    static template = "agente_financiero.GfDashboard";
    static components = {
        GfTabSummary,
        GfTabIndicators,
        GfTabResults,
        GfTabDiagnosis,
        GfTabCash,
        GfTabInventory,
        GfTabBsc,
    };
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");
        this.dialog = useService("dialog");
        this.notification = useService("notification");
        this.voice = useService("gf_voice");
        this.voiceState = useState(this.voice.state);
        this.keepLast = new KeepLast();
        this.expertLoaded = false;

        this.state = useState({
            loading: true,
            data: null,
            tab: "summary",
            expert: false,
            companyId: null,
            period: null,
            analyticId: "",
            analytics: [],
            question: "",
            asking: false,
            refreshingInventory: false,
        });

        // Stable callbacks shared with the tabs (one object, so the tabs are not re-rendered for nothing).
        this.api = markRaw({
            ask: (prompt) => this.ask(prompt),
            openKpi: (kpi) => this.openKpi(kpi),
            drill: (concept, months) => this.drill(concept, months),
            doAction: (action) => this.actionService.doAction(action),
            openInventorySignal: (signal) => this.openInventorySignal(signal),
            refreshInventory: () => this.refreshInventory(),
            goTab: (tab) => (this.state.tab = tab),
        });

        onWillStart(async () => {
            await this.load();
            await this.loadAnalytics();
        });
    }

    // ── Getters ────────────────────────────────────────────────────────────

    get tabs() {
        return [
            { id: "summary", name: _t("Resumen"), icon: "fa-heartbeat" },
            { id: "indicators", name: _t("Indicadores"), icon: "fa-tachometer" },
            { id: "results", name: _t("Resultados"), icon: "fa-bar-chart" },
            { id: "diagnosis", name: _t("Diagnóstico"), icon: "fa-stethoscope" },
            { id: "cash", name: _t("Caja 13 semanas"), icon: "fa-money" },
            { id: "inventory", name: _t("Inventario y TRM"), icon: "fa-cubes" },
            { id: "bsc", name: _t("Balanced Scorecard"), icon: "fa-bullseye" },
        ];
    }

    get data() {
        return this.state.data;
    }

    get symbol() {
        return this.data?.company?.currency_symbol || "$";
    }

    get companies() {
        return this.data?.companies || [];
    }

    get dataQuality() {
        return this.data?.data_quality || [];
    }

    get cubeLastBuild() {
        const value = this.data?.cube_last_build;
        if (!value) {
            return "";
        }
        try {
            return formatDateTime(deserializeDateTime(value));
        } catch {
            return value;
        }
    }

    get analyticIds() {
        return this.state.analyticId ? [parseInt(this.state.analyticId, 10)] : [];
    }

    // ── Data ───────────────────────────────────────────────────────────────

    async load() {
        this.state.loading = true;
        const result = await this.keepLast.add(
            this.orm
                .call("gf.engine", "get_dashboard", [], {
                    company_id: this.state.companyId || false,
                    period: this.state.period || false,
                    analytic_ids: this.analyticIds,
                })
                .catch((error) => {
                    this.state.loading = false;
                    throw error;
                })
        );
        this.state.data = markRaw(result);
        this.state.companyId = result.company?.id || this.state.companyId;
        this.state.period = result.period || this.state.period;
        if (!this.expertLoaded) {
            this.state.expert = Boolean(result.expert);
            this.expertLoaded = true;
        }
        this.state.loading = false;
    }

    async loadAnalytics() {
        const domain = this.state.companyId
            ? ["|", ["company_id", "=", false], ["company_id", "=", this.state.companyId]]
            : [];
        try {
            const records = await this.orm.searchRead(
                "account.analytic.account",
                domain,
                ["id", "display_name"],
                { limit: 200, order: "name" }
            );
            this.state.analytics = records;
        } catch {
            // The user may not have access to analytic accounting: the filter simply stays empty.
            this.state.analytics = [];
        }
    }

    // ── Filters ────────────────────────────────────────────────────────────

    async onCompanyChange(ev) {
        this.state.companyId = parseInt(ev.target.value, 10) || null;
        this.state.analyticId = "";
        await Promise.all([this.load(), this.loadAnalytics()]);
    }

    async onPeriodChange(ev) {
        const value = ev.target.value;
        if (!/^\d{4}-\d{2}$/.test(value || "")) {
            return;
        }
        this.state.period = value;
        await this.load();
    }

    async onAnalyticChange(ev) {
        this.state.analyticId = ev.target.value;
        await this.load();
    }

    onToggleExpert(ev) {
        this.state.expert = ev.target.checked;
    }

    selectTab(tab) {
        this.state.tab = tab;
    }

    // ── Actions ────────────────────────────────────────────────────────────

    onQuestionKeydown(ev) {
        if (ev.key === "Enter") {
            ev.preventDefault();
            this.askQuestion();
        }
    }

    get isDictating() {
        return this.voiceState.listeningThreadId === "dashboard";
    }

    dictateQuestion() {
        if (this.isDictating) {
            this.voice.stopListening();
            return;
        }
        this.voice.dictate("dashboard", async (text) => {
            this.state.question = text;
            await this.ask(`${this.voice.mark} ${text}`);
            this.state.question = "";
        });
    }

    async askQuestion() {
        const prompt = (this.state.question || "").trim();
        if (!prompt) {
            this.notification.add(_t("Escribe tu pregunta para el Agente Financiero."), { type: "info" });
            return;
        }
        await this.ask(prompt);
        this.state.question = "";
    }

    async ask(prompt) {
        if (this.state.asking) {
            return;
        }
        this.state.asking = true;
        try {
            const action = await this.orm.call("gf.engine", "action_ask", [prompt], {
                company_id: this.state.companyId || false,
            });
            if (action) {
                await this.actionService.doAction(action);
            }
        } finally {
            this.state.asking = false;
        }
    }

    async drill(concept, months = 1) {
        const action = await this.orm.call("gf.engine", "action_drill", [
            {
                company_id: this.state.companyId || false,
                period: this.state.period,
                concept,
                months,
            },
        ]);
        if (action) {
            await this.actionService.doAction(action);
        }
    }

    openKpi(kpi) {
        this.dialog.add(GfKpiDetailDialog, {
            kpi,
            expert: this.state.expert,
            symbol: this.symbol,
            periodLabel: this.data?.period_label || "",
            glossary: this.data?.glossary || {},
            onDrill: () => this.drill(drillConceptForKpi(kpi.code), 1),
            onAsk: () =>
                this.ask(
                    _t("Explícame el indicador %(name)s de %(period)s: por qué está así y qué puedo hacer.", {
                        name: kpi.name,
                        period: this.data?.period_label || this.state.period,
                    })
                ),
        });
    }

    openInventorySignal(signal) {
        this.actionService.doAction({
            type: "ir.actions.act_window",
            name: signal.name,
            res_model: "gf.inventory.line",
            views: [
                [false, "list"],
                [false, "form"],
            ],
            domain: [
                ["signal", "=", signal.code],
                ["company_id", "=", this.state.companyId],
            ],
            target: "current",
        });
    }

    async refreshInventory() {
        this.state.refreshingInventory = true;
        try {
            await this.orm.call("gf.inventory.line", "action_refresh_company", [this.state.companyId]);
            this.notification.add(_t("Inventario recalculado."), { type: "success" });
            await this.load();
        } finally {
            this.state.refreshingInventory = false;
        }
    }

    async refresh() {
        await this.load();
    }
}

registry.category("actions").add("agente_financiero.dashboard", GfDashboard);
