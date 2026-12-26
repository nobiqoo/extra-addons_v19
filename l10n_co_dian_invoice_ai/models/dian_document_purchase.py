# -*- coding: utf-8 -*-
"""
Purchase order of a document whose XML does not reference it: the open orders of the
vendor are compared with the XML (reference, products, quantities, prices and subtotal).

The code links the order when the evidence is unequivocal: the number of a single
candidate appears in the XML, or a single candidate covers every XML line and the
subtotal. Otherwise the agent compares the candidates with its tools and decides; the
code validates its choice, and the bill created from the order is crossed against the
XML anyway, so a wrong choice can only leave a draft.
"""
import re
import unicodedata

from markupsafe import Markup

from odoo import _, fields, models
from odoo.exceptions import UserError

from .dian_document import _digits, _same_vat
from .dian_document_tools import _ai_tool, _exceeds

AI_PO_CANDIDATES_LIMIT = 10


def _normalize(text):
    text = unicodedata.normalize('NFKD', text or '').encode('ascii', 'ignore').decode().lower()
    return ' '.join(re.findall(r'[a-z0-9]+', text))


class DianDocument(models.Model):
    _inherit = 'dian.document'

    ai_po_match = fields.Selection(
        [('reference', 'Por la referencia en el XML'),
         ('values', 'Por productos y valores'),
         ('agent', 'Elegida por el agente'),
         ('none', 'Ninguna orden corresponde')],
        'Asociación de la orden', copy=False,
        help='Cómo se encontró la orden de compra cuando el XML no la traía.')
    ai_po_match_detail = fields.Text('Detalle de la asociación', copy=False)

    # ── Candidatas ───────────────────────────────────────────────────────────

    def _ai_vat_partners(self):
        """Commercial partners with the NIT of the sender, with or without verification digit."""
        self.ensure_one()
        vat = _digits(self.sender_vat)
        if len(vat) < 6:
            return self.env['res.partner']
        partners = self.env['res.partner'].search([
            ('vat', '=like', vat[:-1] + '%'),
            ('company_id', 'in', (False, self.company_id.id)),
        ], limit=50).filtered(lambda partner: _same_vat(partner.vat, self.sender_vat))
        return partners.commercial_partner_id

    @staticmethod
    def _ai_po_line_pending(line):
        """Quantity of an order line not invoiced yet (received or not)."""
        return line.product_qty - line.qty_invoiced

    def _ai_po_candidates(self):
        """Confirmed orders of the vendor in the company with something left to invoice."""
        self.ensure_one()
        partners = self._ai_vat_partners()
        if not partners:
            return self.env['purchase.order']
        orders = self.env['purchase.order'].search([
            ('partner_id', 'child_of', partners.ids),
            ('company_id', '=', self.company_id.id),
            ('state', '=', 'purchase'),
        ], order='date_order desc', limit=50)
        return orders.filtered(lambda order: any(
            not line.display_type and self._ai_po_line_pending(line) > 0 for line in order.order_line
        ))[:AI_PO_CANDIDATES_LIMIT]

    # ── Comparación ──────────────────────────────────────────────────────────

    def _ai_xml_text(self):
        """Free text of the XML where a vendor may write the order number."""
        self.ensure_one()
        parts = [self.order_reference or '']
        for line in self.invoice_line_ids:
            parts += [line.description or '', line.name or '', line.note or '']
        return '\n'.join(parts)

    def _ai_po_referenced(self, order, text=None):
        """The number of the order (or the vendor reference) appears in the XML, in any format:
        P00470, OC 470, orden de compra No. 470."""
        self.ensure_one()
        text = _normalize(self._ai_xml_text() if text is None else text)
        if order.partner_ref and len(_normalize(order.partner_ref)) >= 3 \
                and re.search(r'(^| )%s( |$)' % re.escape(_normalize(order.partner_ref)), text):
            return True
        number = order.name and re.search(r'(\d+)\D*$', order.name)
        if not number or int(number.group(1)) == 0:
            return False
        digits = str(int(number.group(1)))
        prefix = _normalize(order.name[:number.start(1)]).replace(' ', '')
        prefixes = {'oc', 'orden', 'orden de compra', 'orden compra', 'po', 'pedido'}
        if prefix:
            prefixes.add(prefix)
        pattern = r'(^| )(%s)( no| n| nro| numero)? ?0*%s( |$)' % (
            '|'.join(re.escape(p) for p in sorted(prefixes, key=len, reverse=True)), digits)
        return bool(re.search(pattern, text))

    def _ai_xml_line_matches(self, xml_line, po_line):
        """Same product: by the vendor code or the internal reference, or by the name."""
        product = po_line.product_id
        code = (xml_line.sellers_item_identification or '').strip()
        if code:
            sellers = product.seller_ids.filtered(
                lambda seller: seller.product_code and seller.product_code.strip() == code)
            if sellers or (product.default_code and product.default_code.strip() == code):
                return True
        if product and self._ai_xml_line_product(xml_line, default=False) == product:
            return True
        description = _normalize(xml_line.description or xml_line.name)
        names = {_normalize(product.name), _normalize(po_line.name)} - {''}
        return bool(description) and any(name in description or description in name for name in names)

    def _ai_po_compare(self, order, config=None):
        """Line by line comparison of the XML with the pending lines of an order."""
        self.ensure_one()
        config = config or self._ai_any_config()
        line_amount = config.line_tolerance_amount if config else 1000.0
        line_percent = config.line_tolerance_percent if config else 0.1
        po_lines = order.order_line.filtered(
            lambda line: not line.display_type and self._ai_po_line_pending(line) > 0)
        used = self.env['purchase.order.line']
        lines = []
        matched_amount = 0.0
        for xml_line in self.invoice_line_ids.sorted('line_number'):
            quantity = xml_line.invoiced_quantity or 1.0
            unit_price = xml_line.price_amount / (xml_line.base_quantity or 1.0)
            best = None
            for po_line in po_lines - used:
                if not self._ai_xml_line_matches(xml_line, po_line):
                    continue
                po_price = po_line.price_subtotal / po_line.product_qty if po_line.product_qty else po_line.price_unit
                result = {
                    'po_line': po_line,
                    'po_price': po_price,
                    'price_ok': not _exceeds(unit_price, po_price, line_amount, line_percent),
                    'quantity_ok': quantity <= self._ai_po_line_pending(po_line) + 1e-6,
                }
                if best is None or (result['price_ok'], result['quantity_ok']) > (best['price_ok'], best['quantity_ok']):
                    best = result
            if best:
                used |= best['po_line']
                matched_amount += best['po_price'] * quantity
            lines.append({
                'xml_line': xml_line.line_number,
                'description': xml_line.description or xml_line.name,
                'po_line': best and best['po_line'].id,
                'product': best and best['po_line'].product_id.display_name,
                'price_ok': bool(best and best['price_ok']),
                'quantity_ok': bool(best and best['quantity_ok']),
            })
        pending_amount = sum(
            line.price_subtotal / line.product_qty * self._ai_po_line_pending(line)
            for line in po_lines if line.product_qty)
        subtotal = self.tax_exclusive_amount or sum(self.invoice_line_ids.mapped('line_extension_amount'))
        total_amount = config.total_tolerance_amount if config else 1000.0
        total_percent = config.total_tolerance_percent if config else 0.1
        return {
            'order': order,
            'referenced': self._ai_po_referenced(order),
            'lines': lines,
            'all_lines': bool(lines) and all(
                item['po_line'] and item['price_ok'] and item['quantity_ok'] for item in lines),
            'subtotal_ok': not _exceeds(subtotal, matched_amount, total_amount, total_percent),
            'pending_amount': pending_amount,
            'xml_subtotal': subtotal,
        }

    # ── Asociación ───────────────────────────────────────────────────────────

    def _ai_link_purchase_order(self, order, match, detail):
        self.ensure_one()
        self.write({'purchase_id': order.id, 'ai_po_match': match, 'ai_po_match_detail': detail})
        how = dict(self._fields['ai_po_match'].selection)[match]
        body = Markup('%s<br/>%s') % (
            _('Agente de causación: orden de compra %(order)s asociada al documento %(document)s (%(how)s).',
              order=order.name, document=self.name, how=how.lower()), detail)
        self.sudo().message_post(body=body)
        order.sudo().message_post(body=body)

    def _ai_match_purchase_order(self):
        """Link the order when the evidence is unequivocal. Returns the documents linked."""
        linked = self.browse()
        for document in self.filtered(lambda d: not d.purchase_id and not d.move_id and d.ai_po_match != 'none'
                                      and d.invoice_type == '01' and d.xml_state == 'done'):
            candidates = document._ai_po_candidates()
            if not candidates:
                continue
            config = document._ai_any_config()
            comparisons = [document._ai_po_compare(order, config) for order in candidates]
            referenced = [c for c in comparisons if c['referenced']]
            if len(referenced) == 1:
                order = referenced[0]['order']
                document._ai_link_purchase_order(order, 'reference', _(
                    'El número de la orden %s aparece en el XML.', order.name))
                linked |= document
                continue
            exact = [c for c in comparisons if c['all_lines'] and c['subtotal_ok']]
            if not referenced and len(exact) == 1:
                order = exact[0]['order']
                document._ai_link_purchase_order(order, 'values', _(
                    'Única orden abierta del proveedor que coincide con todas las líneas del XML en producto, '
                    'cantidad y precio, y en el subtotal (%(subtotal)s).', subtotal=exact[0]['xml_subtotal']))
                linked |= document
        return linked

    def _ai_po_pending_decision(self):
        """Without order there are candidates the agent still has to compare."""
        self.ensure_one()
        return not self.purchase_id and self.ai_po_match != 'none' and bool(self._ai_po_candidates())

    # ── Herramientas del agente ──────────────────────────────────────────────

    @_ai_tool
    def _ai_tool_find_purchase_orders(self):
        """Open orders of the vendor compared with the XML, for the model to choose."""
        self.ensure_one()
        if self.purchase_id:
            return {'linked_order': self.purchase_id.name, 'candidates': []}
        config = self._ai_any_config()
        result = []
        for order in self._ai_po_candidates():
            comparison = self._ai_po_compare(order, config)
            result.append({
                'order_id': order.id,
                'name': order.name,
                'vendor_reference': order.partner_ref,
                'date': order.date_order,
                'vendor': order.partner_id.display_name,
                'number_in_xml': comparison['referenced'],
                'all_xml_lines_match': comparison['all_lines'],
                'subtotal_matches': comparison['subtotal_ok'],
                'xml_subtotal': comparison['xml_subtotal'],
                'pending_amount_untaxed': comparison['pending_amount'],
                'line_comparison': [{key: value for key, value in item.items() if key != 'po_line'}
                                    for item in comparison['lines']],
                'lines': [{
                    'product': line.product_id.display_name,
                    'description': line.name,
                    'ordered': line.product_qty,
                    'received': line.qty_received,
                    'invoiced': line.qty_invoiced,
                    'pending_to_invoice': self._ai_po_line_pending(line),
                    'unit_price': line.price_unit,
                    'discount': line.discount,
                } for line in order.order_line.filtered(lambda l: not l.display_type)],
            })
        return {'xml_subtotal': self.tax_exclusive_amount, 'candidates': result}

    @_ai_tool
    def _ai_tool_link_purchase_order(self, order_id, reason):
        """Link the chosen order, or record that none of the candidates is the right one."""
        self.ensure_one()
        order_id = int(order_id or 0)
        if self.purchase_id:
            return {'linked_order': self.purchase_id.name, 'already_linked': True}
        if self.move_id:
            raise UserError(_('El documento ya tiene factura: no se le puede asociar una orden.'))
        if not order_id:
            self.write({'ai_po_match': 'none', 'ai_po_match_detail': reason})
            self.sudo().message_post(body=_(
                'Agente de causación: ninguna orden de compra abierta del proveedor corresponde al documento. %s',
                reason))
            return {'linked_order': None, 'policy': 'Se aplica la política de orden de compra de la compañía.'}
        order = self._ai_po_candidates().filtered(lambda candidate: candidate.id == order_id)
        if not order:
            raise UserError(_(
                'La orden %s no es una orden abierta de este proveedor en la compañía: elija una de las '
                'candidatas o use 0 si ninguna corresponde.', order_id))
        self._ai_link_purchase_order(order, 'agent', reason)
        return {'linked_order': order.name}
