# -*- coding: utf-8 -*-
"""
The reception of DIAN documents (l10n_co_dian_invoice_synchronizer, and the XML, RADIAN
events and mail intake of the received documents that lived in this module) was merged
into l10n_co_dian_invoice_ai.

The external ids of those records are moved to that module before either module loads
its data, without changing any version: otherwise the update would create them again in
the new module (duplicated views and menus) and delete the old ones as removed data.
Both modules call it when they are installed or updated; once moved, it does nothing.
"""
import logging

_logger = logging.getLogger(__name__)

TARGET_MODULE = 'l10n_co_dian_invoice_ai'
SYNCHRONIZER_MODULE = 'l10n_co_dian_invoice_synchronizer'

# Models whose definition or extension moved: their model, field, selection, constraint and
# inheritance external ids of this module move with them.
MOVED_MODELS = (
    'dian.document',
    'dian.document.invoice.line',
    'dian.document.tax.total',
    'dian.document.xml.fetch.wizard',
    'dian.event.mixin',
    'dian.invoice.intake',
    'dian.invoice.synchronizer',
    'dian.sync',
    'fetchmail.server',
)

# Records of the data files that moved, and fields added to models that stay in this module
MOVED_XMLIDS = (
    'access_dian_document_invoice_line',
    'access_dian_document_tax_total',
    'access_dian_document_xml_fetch_wizard',
    'access_dian_invoice_intake_invoice',
    'access_dian_invoice_intake_manager',
    'action_dian_document_xml_fetch_wizard',
    'action_dian_invoice_intake',
    'action_fetchmail_server_company',
    'action_match_dian_documents',
    'cron_dian_document_fetch_xml',
    'cron_dian_document_fetch_xml_ir_actions_server',
    'group_dian_invoice_intake',
    'ir_actions_server_dian_doc_event_030',
    'ir_actions_server_dian_doc_event_032',
    'ir_actions_server_dian_doc_event_033',
    'ir_actions_server_dian_doc_event_status',
    'menu_dian_invoice_intake',
    'menu_fetchmail_server_company',
    'rule_dian_document_invoice_line_company_comp',
    'rule_dian_document_tax_total_company_comp',
    'rule_dian_invoice_intake_company_comp',
    'seq_dian_invoice_intake',
    'view_dian_document_all_list_xml',
    'view_dian_document_form_events',
    'view_dian_document_form_xml',
    'view_dian_document_invoice_line_form',
    'view_dian_document_no_invoice_list_xml',
    'view_dian_document_no_purchase_list_xml',
    'view_dian_document_ready_tree_events',
    'view_dian_document_search_events',
    'view_dian_document_search_xml',
    'view_dian_document_tax_total_form',
    'view_dian_document_tree_events',
    'view_dian_document_xml_fetch_wizard_form',
    'view_dian_invoice_intake_form',
    'view_dian_invoice_intake_list',
    'view_dian_invoice_intake_search',
    'view_dian_sync_form_xml',
    'view_dian_sync_tree_xml',
    'view_fetchmail_server_list_company',
    'field_history_dian_event__document_id',
    'field_dian_event_send_wizard__document_ids',
    'field_dian_event_send_error__document_id',
    'field_res_company__dian_intake_send_acknowledgment',
)


def move_dian_reception_xmlids(cr):
    """Move the external ids of the merged reception to l10n_co_dian_invoice_ai."""
    cr.execute("""
        SELECT 1 FROM ir_model_data
         WHERE module = %s OR (module = 'l10n_co_bloodo' AND name = 'model_dian_document')
         LIMIT 1
    """, [SYNCHRONIZER_MODULE])
    if not cr.rowcount:
        return
    cr.execute("""
        WITH moved_model AS (
            SELECT id FROM ir_model WHERE model IN %(models)s
        ), moved_field AS (
            SELECT id FROM ir_model_fields WHERE model_id IN (SELECT id FROM moved_model)
        )
        SELECT d.id, d.name FROM ir_model_data d
         WHERE d.module = %(synchronizer)s
            OR (d.module = 'l10n_co_bloodo' AND (
                d.name IN %(names)s
                OR (d.model = 'ir.model' AND d.res_id IN (SELECT id FROM moved_model))
                OR (d.model = 'ir.model.fields' AND d.res_id IN (SELECT id FROM moved_field))
                OR (d.model = 'ir.model.fields.selection' AND d.res_id IN (
                    SELECT id FROM ir_model_fields_selection
                     WHERE field_id IN (SELECT id FROM moved_field)))
                OR (d.model = 'ir.model.constraint' AND d.res_id IN (
                    SELECT id FROM ir_model_constraint WHERE model IN (SELECT id FROM moved_model)))
                OR (d.model = 'ir.model.relation' AND d.res_id IN (
                    SELECT id FROM ir_model_relation WHERE model IN (SELECT id FROM moved_model)))
                OR (d.model = 'ir.model.inherit' AND d.res_id IN (
                    SELECT id FROM ir_model_inherit WHERE model_id IN (SELECT id FROM moved_model)))
            ))
         ORDER BY d.id
    """, {'models': MOVED_MODELS, 'names': MOVED_XMLIDS, 'synchronizer': SYNCHRONIZER_MODULE})
    rows = cr.fetchall()
    cr.execute("SELECT name FROM ir_model_data WHERE module = %s", [TARGET_MODULE])
    target_names = {name for name, in cr.fetchall()}
    to_move, to_delete = [], []
    for imd_id, name in rows:
        # The same record (e.g. the model) can already have its external id in the target
        if name in target_names:
            to_delete.append(imd_id)
        else:
            to_move.append(imd_id)
            target_names.add(name)
    if to_move:
        cr.execute("UPDATE ir_model_data SET module = %s WHERE id IN %s", [TARGET_MODULE, tuple(to_move)])
    if to_delete:
        cr.execute("DELETE FROM ir_model_data WHERE id IN %s", [tuple(to_delete)])
    # The synchronizer has no code anymore: all its records belong now to the target module
    cr.execute("""
        UPDATE ir_module_module SET state = 'uninstalled', latest_version = NULL
         WHERE name = %s AND state != 'uninstalled'
    """, [SYNCHRONIZER_MODULE])
    cr.execute("DELETE FROM ir_module_module_dependency WHERE name = %s", [SYNCHRONIZER_MODULE])
    _logger.info(
        'DIAN reception merged into %s: %s external ids moved, %s duplicated ones removed.',
        TARGET_MODULE, len(to_move), len(to_delete))
