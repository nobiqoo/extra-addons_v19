import { AccountReport } from "@account_reports/components/account_report/account_report";
import { AgedPartnerBalanceFilters } from "@account_reports/components/aged_partner_balance/filters";

export class StatementCwReportFilters extends AgedPartnerBalanceFilters {
    static template = "account_reports_statement_cw.StatementCwReportFilters";
}

AccountReport.registerCustomComponent(StatementCwReportFilters);
