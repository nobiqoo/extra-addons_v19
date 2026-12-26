# -*- coding: utf-8 -*-
"""Lectura de soportes de gastos (foto o PDF) con el proveedor de IA que elija la compañía.

Usa el servicio de modelos del módulo IA de Odoo (OpenAI, Gemini y los proveedores que agreguen
otros módulos, como Claude con ai_anthropic). El modelo devuelve un JSON con la estructura de
EXPENSE_AI_SCHEMA y con él se llenan solo los campos vacíos del gasto, que queda en borrador.
"""
import json
import logging
import re
from datetime import date

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# Formatos que aceptan todos los proveedores (OpenAI, Gemini y Claude)
EXPENSE_AI_MIMETYPES = ('image/jpeg', 'image/png', 'image/webp', 'image/gif', 'application/pdf')
EXPENSE_AI_MAX_FILE_SIZE = 10 * 1024 * 1024
# Por encima de esta cantidad, los soportes se leen en segundo plano
EXPENSE_AI_SYNC_LIMIT = 5
EXPENSE_AI_CRON_BATCH = 20
# Categorías que se listan a la IA (cada una ocupa pocos tokens)
EXPENSE_AI_MAX_CATEGORIES = 500


def _nullable(json_type, description):
    return {'type': [json_type, 'null'], 'description': description}


EXPENSE_AI_SCHEMA = {
    'type': 'object',
    'additionalProperties': False,
    'properties': {
        'es_soporte': {
            'type': 'boolean',
            'description': 'true si el archivo es una factura, recibo, tiquete o comprobante de un gasto.',
        },
        'fecha': _nullable('string', 'Fecha de la compra en formato AAAA-MM-DD.'),
        'total': _nullable('number', 'Total pagado, con impuestos y propina, como número sin separadores de miles.'),
        'moneda': _nullable('string', 'Código ISO 4217 de la moneda (COP, USD, EUR...).'),
        'iva': _nullable('number', 'Valor total del IVA, si aparece.'),
        'proveedor_nombre': _nullable('string', 'Razón social o nombre del establecimiento.'),
        'proveedor_nit': _nullable('string', 'NIT o cédula del proveedor, solo dígitos y sin dígito de verificación.'),
        'proveedor_dv': _nullable('string', 'Dígito de verificación del NIT, si aparece.'),
        'numero_factura': _nullable('string', 'Número de la factura o del recibo, con su prefijo.'),
        'cufe': _nullable('string', 'CUFE de la factura electrónica, si aparece.'),
        'descripcion': _nullable('string', 'Descripción corta del gasto (máximo 60 caracteres).'),
        'categoria_id': _nullable('integer', 'Id de la categoría de gasto más adecuada, tomado de la lista dada.'),
        'confianza': {
            'type': 'string',
            'enum': ['alta', 'media', 'baja'],
            'description': 'Qué tan legible y seguro es lo extraído.',
        },
        'observaciones': _nullable('string', 'Dudas o advertencias sobre la lectura (ilegible, recortado, etc.).'),
    },
    'required': [
        'es_soporte', 'fecha', 'total', 'moneda', 'iva', 'proveedor_nombre', 'proveedor_nit', 'proveedor_dv',
        'numero_factura', 'cufe', 'descripcion', 'categoria_id', 'confianza', 'observaciones',
    ],
}

EXPENSE_AI_SYSTEM_PROMPT = """Eres un asistente contable que lee soportes de gastos de empleados en Colombia:
facturas electrónicas, tiquetes POS, recibos de caja, cuentas de cobro, peajes, taxis y similares.
Extrae los datos del soporte adjunto y responde únicamente con el JSON pedido.

Reglas:
- Si el archivo no es un soporte de un gasto, responde es_soporte=false y deja los demás datos en null.
- Usa null cuando un dato no aparezca o no sea legible. No inventes datos.
- En Colombia el punto suele separar miles y la coma los decimales: "$ 45.900,00" es 45900.
- El total es el valor final pagado (con IVA, impuesto al consumo y propina).
- El NIT va sin puntos ni guiones y sin el dígito de verificación; el dígito va aparte en proveedor_dv.
- La moneda por defecto es COP si el soporte es colombiano y no indica otra.
- La categoría debe ser uno de los ids de la lista de categorías; si ninguna aplica, usa null."""


class HrExpense(models.Model):
    _inherit = 'hr.expense'

    ai_extract_state = fields.Selection(
        selection=[
            ('to_read', 'Por leer con IA'),
            ('done', 'Leído con IA'),
            ('error', 'Error de lectura con IA'),
        ],
        string='Lectura con IA',
        copy=False,
        readonly=True,
    )
    ai_extract_error = fields.Char(string='Error de lectura con IA', copy=False, readonly=True)
    ai_extract_available = fields.Boolean(compute='_compute_ai_extract_available')
    ai_extract_mode = fields.Selection(related='company_id.expense_ai_extract_mode', string='Modo de lectura con IA')
    # Soportes subidos desde el diálogo de la línea del reporte antes de que el gasto exista: se adjuntan al guardar
    receipt_upload_ids = fields.Many2many(
        comodel_name='ir.attachment', relation='hr_expense_receipt_upload_rel', column1='expense_id',
        column2='attachment_id', string='Soportes por adjuntar', copy=False,
    )
    # Resumen de una lectura hecha en el diálogo: se publica en el historial del gasto al guardar
    ai_extract_summary = fields.Html(string='Resumen de la lectura con IA', copy=False, sanitize=True)

    @api.depends('company_id.expense_ai_extract_mode', 'state', 'message_main_attachment_id')
    def _compute_ai_extract_available(self):
        for expense in self:
            expense.ai_extract_available = (
                expense.company_id.expense_ai_extract_mode != 'off'
                and expense.state == 'draft'
                and bool(expense.message_main_attachment_id)
            )

    # ------------------------------------------------------------------
    # Soportes subidos desde el diálogo de la línea del reporte
    # ------------------------------------------------------------------

    @api.model
    def _pop_receipt_values(self, vals):
        """Saca de vals los soportes pendientes (comandos many2many) y el resumen de la lectura."""
        attachment_ids = []
        for command in vals.pop('receipt_upload_ids', None) or []:
            if command[0] == 6:
                attachment_ids += list(command[2] or [])
            elif command[0] == 4:
                attachment_ids.append(command[1])
        summary = vals.pop('ai_extract_summary', False)
        if summary and summary != '<p><br></p>':
            # Ya se leyó en el diálogo (el estado es de solo lectura y el cliente no lo envía): no se vuelve a leer
            vals.update({'ai_extract_state': 'done', 'ai_extract_error': False})
        return attachment_ids, summary

    def _attach_uploaded_receipts(self, attachment_ids, summary):
        self.ensure_one()
        attachments = self.env['ir.attachment'].sudo().browse(attachment_ids).exists().filtered(
            lambda att: att.res_model == self._name and att.res_id in (0, self.id)
            and (att.create_uid == self.env.user or self.env.su))
        if attachments:
            attachments.write({'res_id': self.id})
            self._message_set_main_attachment_id(attachments[-1:], force=True)
        if summary and summary != '<p><br></p>':
            self.message_post(body=Markup(summary))

    @api.model_create_multi
    def create(self, vals_list):
        pending = [self._pop_receipt_values(vals) for vals in vals_list]
        expenses = super().create(vals_list)
        for expense, (attachment_ids, summary) in zip(expenses, pending):
            if attachment_ids or summary:
                expense._attach_uploaded_receipts(attachment_ids, summary)
        return expenses

    def write(self, vals):
        if 'receipt_upload_ids' not in vals and 'ai_extract_summary' not in vals:
            return super().write(vals)
        vals = dict(vals)
        attachment_ids, summary = self._pop_receipt_values(vals)
        res = super().write(vals) if vals else True
        for expense in self:
            expense._attach_uploaded_receipts(attachment_ids, summary)
        return res

    @api.model
    def ai_read_receipt_values(self, attachment_ids=None, expense_id=False, company_id=False, current=None):
        """Lee con IA un soporte desde el diálogo de la línea del reporte, sin escribir en la base:
        devuelve los valores para llenar el formulario (solo lo vacío) y el resumen para el historial."""
        company = self.env['res.company'].browse(company_id).exists() or self.env.company
        if company.expense_ai_extract_mode == 'off':
            return {'error': _("La lectura de soportes con IA no está activa. Actívela en Gastos › Configuración › Ajustes.")}
        expense = self.browse(expense_id).exists() if expense_id else self.browse()
        attachment = self.env['ir.attachment']
        if attachment_ids:
            attachment = self.env['ir.attachment'].sudo().browse(attachment_ids).exists().filtered(
                lambda att: att.res_model == self._name and att.res_id in (0, expense.id)
                and att.create_uid == self.env.user and att.mimetype in EXPENSE_AI_MIMETYPES)[-1:]
        if not attachment and expense:
            attachment = expense._ai_get_receipt()
        if not attachment:
            return {'error': _("Suba primero el soporte (foto JPG, PNG, WEBP o PDF).")}
        reader = expense or self.new({'company_id': company.id})
        try:
            data = reader._ai_extract_request(attachment)
            if not data.get('es_soporte'):
                raise UserError(_("El archivo no parece un soporte de gasto.%s",
                                  " %s" % data['observaciones'] if data.get('observaciones') else ''))
            vals, applied, notes = reader._ai_prepare_values(data, current or {})
        except UserError as error:
            return {'error': error.args[0]}
        values = {}
        for name, value in vals.items():
            field = self._fields[name]
            if field.type == 'many2one':
                record = self.env[field.comodel_name].browse(value)
                values[name] = {'id': record.id, 'display_name': record.display_name}
            elif field.type == 'date':
                values[name] = fields.Date.to_string(value)
            else:
                values[name] = value
        values.update({
            'ai_extract_state': 'done',
            'ai_extract_error': False,
            'ai_extract_summary': str(reader._ai_summary_body(data, applied, notes, company)),
        })
        message = _("Datos leídos: %s.", ", ".join(applied)) if applied else _("No se cambió ningún dato del gasto.")
        if notes:
            message += " " + " ".join(notes)
        return {'values': values, 'message': message}

    # ------------------------------------------------------------------
    # Disparadores
    # ------------------------------------------------------------------

    def _message_set_main_attachment_id(self, attachments, force=False, filter_xml=True):
        super()._message_set_main_attachment_id(attachments, force=force, filter_xml=filter_xml)
        if attachments:
            to_read = self.filtered(lambda e: e.company_id.expense_ai_extract_mode == 'auto' and e.state == 'draft'
                                    and not e.sample and e.ai_extract_state != 'done')
            if to_read:
                to_read.ai_extract_state = 'to_read'
                self.env.ref('hr_expense_baseline.ir_cron_expense_ai_extract')._trigger()

    def _autosend_for_digitization(self):
        # Con la lectura con IA activa no se envía también a la digitalización por créditos IAP
        return super(HrExpense, self.filtered(
            lambda e: e.company_id.expense_ai_extract_mode == 'off'))._autosend_for_digitization()

    def action_ai_extract(self):
        """Botón 'Leer con IA' del gasto y acción de la lista: lee hasta EXPENSE_AI_SYNC_LIMIT soportes
        de inmediato; si son más, quedan en cola y los lee la acción planificada."""
        expenses = self.filtered(lambda e: e.state == 'draft' and e._ai_get_receipt())
        if not expenses:
            raise UserError(_("Ninguno de los gastos seleccionados está en borrador con un soporte (foto o PDF) adjunto."))
        if 'off' in expenses.company_id.mapped('expense_ai_extract_mode'):
            raise UserError(_("La lectura de soportes con IA no está activa. Actívela en Gastos › Configuración › Ajustes."))
        if len(expenses) > EXPENSE_AI_SYNC_LIMIT:
            expenses.write({'ai_extract_state': 'to_read', 'ai_extract_error': False})
            self.env.ref('hr_expense_baseline.ir_cron_expense_ai_extract')._trigger()
            return self._ai_notification(
                _("Se están leyendo %s soportes en segundo plano. Recargue en unos minutos para ver los datos.",
                  len(expenses)), 'info')
        expenses._ai_extract()
        failed = expenses.filtered(lambda e: e.ai_extract_state == 'error')
        if failed:
            return self._ai_notification(
                "\n".join("%s: %s" % (e.name, e.ai_extract_error) for e in failed), 'warning',
                title=_("No se pudieron leer %(failed)s de %(total)s soportes", failed=len(failed), total=len(expenses)))
        message = _("Se leyó el soporte con IA.") if len(expenses) == 1 else \
            _("Se leyeron %s soportes con IA.", len(expenses))
        return self._ai_notification(message + " " + _("Revise los datos antes de enviar el gasto."), 'success')

    @api.model
    def _ai_notification(self, message, notif_type, title=False):
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': title or _("Lectura con IA"),
                'message': message,
                'type': notif_type,
                'sticky': notif_type == 'warning',
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    @api.model
    def _cron_ai_extract(self):
        domain = [('ai_extract_state', '=', 'to_read'), ('state', '=', 'draft')]
        total = self.search_count(domain)
        expenses = self.search(domain, limit=EXPENSE_AI_CRON_BATCH)
        cron = self.env['ir.cron']
        for done, expense in enumerate(expenses, start=1):
            expense._ai_extract()
            cron._commit_progress(1, remaining=total - done)
        if total > len(expenses):
            self.env.ref('hr_expense_baseline.ir_cron_expense_ai_extract')._trigger()

    # ------------------------------------------------------------------
    # Lectura
    # ------------------------------------------------------------------

    def _ai_get_receipt(self):
        """Soporte a leer: el adjunto principal o, si no es imagen/PDF, el último adjunto que lo sea."""
        self.ensure_one()
        attachment = self.message_main_attachment_id
        if attachment.mimetype in EXPENSE_AI_MIMETYPES:
            return attachment
        return self.env['ir.attachment'].search([
            ('res_model', '=', self._name), ('res_id', '=', self.id), ('mimetype', 'in', EXPENSE_AI_MIMETYPES),
        ], order='id desc', limit=1)

    def _ai_extract(self):
        """Lee el soporte de cada gasto y llena sus datos. Los errores quedan en el gasto, no se propagan."""
        for expense in self:
            try:
                with self.env.cr.savepoint():
                    data = expense._ai_extract_request()
                    expense._ai_extract_apply(data)
                    expense.write({'ai_extract_state': 'done', 'ai_extract_error': False})
            except UserError as error:
                expense._ai_extract_fail(error.args[0])
            except Exception as error:  # noqa: BLE001 - un soporte con error no debe detener a los demás
                _logger.exception("Error leyendo con IA el soporte del gasto %s", expense.id)
                expense._ai_extract_fail(str(error))

    def _ai_extract_fail(self, message):
        self.write({'ai_extract_state': 'error', 'ai_extract_error': (message or '')[:250]})
        self.message_post(body=_("No se pudo leer el soporte con IA: %s", message))

    def _ai_categories_domain(self):
        """Categorías que la IA puede sugerir: las de gasto sin costo fijo (las de costo fijo calculan su total)."""
        return [('can_be_expensed', '=', True), ('standard_price', '=', 0),
                ('company_id', 'in', (False, self.company_id.id))]

    def _ai_get_categories(self):
        return self.env['product.product'].search(self._ai_categories_domain(), order='name', limit=EXPENSE_AI_MAX_CATEGORIES)

    def _ai_extract_request(self, attachment=None):
        self.ensure_one()
        from odoo.addons.ai.utils.llm_api_service import LLMApiService  # noqa: PLC0415
        from odoo.addons.ai.utils.llm_providers import get_provider  # noqa: PLC0415

        company = self.company_id
        model = company.expense_ai_llm_model
        if not model:
            raise UserError(_("Seleccione el modelo de IA para leer los soportes en Gastos › Configuración › Ajustes."))
        attachment = attachment or self._ai_get_receipt()
        if not attachment:
            raise UserError(_("El gasto no tiene un soporte en foto (JPG, PNG, WEBP) o PDF."))
        if attachment.file_size > EXPENSE_AI_MAX_FILE_SIZE:
            raise UserError(_("El soporte %s supera los 10 MB.", attachment.name))

        system_prompt = EXPENSE_AI_SYSTEM_PROMPT
        if company.expense_ai_instructions:
            system_prompt += "\n\nInstrucciones de la compañía:\n%s" % company.expense_ai_instructions
        categories = self._ai_get_categories()
        user_prompt = "%s\n%s\n\n%s" % (
            _("Categorías de gasto disponibles (id | nombre):"),
            "\n".join("%s | %s" % (product.id, product.display_name) for product in categories) or "-",
            _("Lee el soporte adjunto. Moneda de la compañía: %s.", company.currency_id.name),
        )
        files = [{
            'mimetype': attachment.mimetype,
            'value': attachment.sudo().datas.decode(),
            'file_ref': attachment.name,
        }]
        try:
            responses = LLMApiService(self.env, get_provider(self.env, model)).request_llm(
                model, [system_prompt], [user_prompt], files=files, schema=EXPENSE_AI_SCHEMA, temperature=0.2,
            )
        except UserError as error:
            message = error.args[0]
            if 'API key' in message:
                message = _("No hay clave de API para el proveedor del modelo %s. Configúrela en Ajustes › IA.", model)
            raise UserError(message) from error
        return self._ai_parse_response(responses)

    @api.model
    def _ai_parse_response(self, responses):
        text = "\n".join(response for response in responses or () if response).strip()
        text = re.sub(r'^```(?:json)?\s*|\s*```$', '', text)
        try:
            data = json.loads(text)
        except ValueError:
            match = re.search(r'\{.*\}', text, re.S)
            if not match:
                raise UserError(_("La IA no devolvió datos legibles.")) from None
            data = json.loads(match.group(0))
        if not isinstance(data, dict):
            raise UserError(_("La IA no devolvió datos legibles."))
        return data

    # ------------------------------------------------------------------
    # Aplicación de los datos leídos
    # ------------------------------------------------------------------

    @api.model
    def _ai_find_partner(self, nit, dv=None):
        digits = re.sub(r'\D', '', nit or '')
        if len(digits) < 5:
            return self.env['res.partner']
        candidates = self.env['res.partner'].search([('vat', 'ilike', digits[:5])], limit=200)
        valid = {digits, digits + re.sub(r'\D', '', dv or '')}
        matches = candidates.filtered(lambda p: re.sub(r'\D', '', p.vat or '') in valid
                                      or re.sub(r'\D', '', p.vat or '')[:-1] == digits)
        return matches.filtered(lambda p: not p.parent_id)[:1] or matches[:1]

    def _ai_is_untitled(self, name=None):
        prefix = self._get_untitled_expense_name('').strip()
        name = self.name if name is None else name
        return not name or name.strip().startswith(prefix)

    def _ai_current_values(self):
        self.ensure_one()
        return {
            'total_amount_currency': self.total_amount_currency,
            'currency_id': self.currency_id.id,
            'name': self.name,
            'partner_id': self.partner_id.id,
            'invoice_ref': self.invoice_ref if 'invoice_ref' in self._fields else False,
        }

    def _ai_prepare_values(self, data, current):
        """Valores a aplicar según lo leído. Un gasto nuevo (total en cero) se llena completo; en uno ya
        diligenciado solo se completan los datos vacíos. Devuelve (valores, datos aplicados, avisos)."""
        fresh = not current.get('total_amount_currency')
        vals, applied, notes = {}, [], []
        category = self.env['product.product'].browse(data.get('categoria_id') or 0).exists()
        if category and fresh and category.filtered_domain(self._ai_categories_domain()):
            vals['product_id'] = category.id
            applied.append(_("Categoría"))
        if fresh and data.get('total'):
            currency = self.env['res.currency'].search([('name', '=', (data.get('moneda') or '').upper())], limit=1)
            if currency and currency.id != current.get('currency_id'):
                vals['currency_id'] = currency.id
            elif data.get('moneda') and not currency:
                notes.append(_("La moneda %s no está activa: se dejó la del gasto.", data['moneda']))
            vals['total_amount_currency'] = data['total']
            applied.append(_("Total"))
        if fresh and data.get('fecha'):
            try:
                read_date = date.fromisoformat(data['fecha'])
            except ValueError:
                notes.append(_("Fecha no válida: %s", data['fecha']))
            else:
                if read_date > fields.Date.context_today(self):
                    notes.append(_("La fecha leída (%s) es futura: no se aplicó.", data['fecha']))
                else:
                    vals['date'] = read_date
                    applied.append(_("Fecha"))
        if data.get('descripcion') and (fresh or self._ai_is_untitled(current.get('name') or '')):
            vals['name'] = data['descripcion'][:120]
            applied.append(_("Descripción"))
        if data.get('proveedor_nit') and not current.get('partner_id'):
            partner = self._ai_find_partner(data['proveedor_nit'], data.get('proveedor_dv'))
            if partner:
                vals['partner_id'] = partner.id
                applied.append(_("Tercero"))
            else:
                notes.append(_("No existe un contacto con NIT %s: asígnelo o créelo a mano.", data['proveedor_nit']))
        if data.get('numero_factura') and 'invoice_ref' in self._fields and not current.get('invoice_ref'):
            vals['invoice_ref'] = data['numero_factura'][:64]
            applied.append(_("Número de factura"))
        return vals, applied, notes

    def _ai_extract_apply(self, data):
        """Llena un gasto guardado con lo leído y deja el resumen en su historial."""
        self.ensure_one()
        if not data.get('es_soporte'):
            raise UserError(_("El archivo adjunto no parece un soporte de gasto.%s",
                              " %s" % data['observaciones'] if data.get('observaciones') else ''))
        vals, applied, notes = self._ai_prepare_values(data, self._ai_current_values())
        # La categoría primero: al cambiarla se recalculan cuenta e impuestos, luego se fijan total y fecha
        if 'product_id' in vals:
            self.product_id = vals.pop('product_id')
        if vals:
            self.write(vals)
        self.message_post(body=self._ai_summary_body(data, applied, notes))

    def _ai_summary_body(self, data, applied, notes, company=None):
        company = company or self.company_id
        labels = [
            (_("Fecha"), data.get('fecha')),
            (_("Total"), data.get('total') and "%s %s" % (data['total'], data.get('moneda') or '')),
            (_("IVA"), data.get('iva')),
            (_("Proveedor"), data.get('proveedor_nombre')),
            (_("NIT"), data.get('proveedor_nit') and "%s%s" % (
                data['proveedor_nit'], "-%s" % data['proveedor_dv'] if data.get('proveedor_dv') else '')),
            (_("Factura"), data.get('numero_factura')),
            (_("CUFE"), data.get('cufe')),
            (_("Confianza"), data.get('confianza')),
            (_("Observaciones"), data.get('observaciones')),
        ]
        rows = Markup('').join(
            Markup("<li><b>%s:</b> %s</li>") % (label, value) for label, value in labels if value not in (None, False, '')
        )
        body = Markup("<p>%s</p><ul>%s</ul>") % (
            _("Soporte leído con IA (%s).", company.expense_ai_llm_model), rows)
        body += Markup("<p>%s</p>") % (
            _("Datos aplicados: %s.", ", ".join(applied)) if applied else _("No se cambió ningún dato del gasto."))
        if notes:
            body += Markup("<ul>%s</ul>") % Markup('').join(Markup("<li>%s</li>") % escape(note) for note in notes)
        return body


class HrExpenseSheet(models.Model):
    _inherit = 'hr.expense.sheet'

    ai_extract_available = fields.Boolean(compute='_compute_ai_extract_available')

    @api.depends('company_id.expense_ai_extract_mode', 'state')
    def _compute_ai_extract_available(self):
        for sheet in self:
            sheet.ai_extract_available = sheet.company_id.expense_ai_extract_mode != 'off' and sheet.state == 'draft'

    def action_ai_extract_lines(self):
        """Lee con IA los soportes de los gastos en borrador del reporte que aún no se han leído."""
        lines = self.expense_line_ids.filtered(lambda line: line.state == 'draft' and line.ai_extract_state != 'done')
        if not lines:
            raise UserError(_("Todos los gastos del reporte ya se leyeron con IA o no están en borrador."))
        return lines.action_ai_extract()
