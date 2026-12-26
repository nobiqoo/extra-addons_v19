# -*- coding: utf-8 -*-

from odoo import fields, models
from odoo.exceptions import ValidationError

# Código de tipo de documento enviado por el sistema de Ilimitum -> l10n_co_document_code
# en l10n_latam.identification.type (ver addons/l10n_co/data/l10n_latam.identification.type.csv).
ILIMITUM_DOCUMENT_TYPE_MAP = {
    'cedula_ciudadania': 'national_citizen_id',
    'cedula_extranjeria': 'foreign_resident_card',
    'pasaporte': 'passport',
    'nit': 'rut',
}

VAT_SEPARATORS = ('.', ',', ' ', '-')


class ResPartner(models.Model):
    _inherit = 'res.partner'

    ilimitum_external_reference = fields.Char(
        string='Referencia externa Ilimitum',
        copy=False,
        index=True,
        readonly=True,
        help=(
            'Identificador de este contacto en el sistema propio de Ilimitum. '
            'Se diligencia automáticamente a través de la integración de '
            'Clientes y Órdenes de Venta; no debe modificarse manualmente.'
        ),
    )

    @staticmethod
    def _ilimitum_normalize_number(number):
        """Quita separadores/espacios del número de documento."""
        if not number:
            return False
        for separator in VAT_SEPARATORS:
            number = number.replace(separator, '')
        return number.strip() or False

    def _ilimitum_resolve_document_type(self, identification_type_code):
        """Resuelve el código de tipo de documento a un l10n_latam.identification.type.

        Devuelve (identification_type, error_message).
        """
        l10n_co_document_code = ILIMITUM_DOCUMENT_TYPE_MAP.get((identification_type_code or '').lower())
        if not l10n_co_document_code:
            return None, (
                f"'identification_type' ('{identification_type_code}') no está soportado. "
                f"Valores válidos: {', '.join(sorted(ILIMITUM_DOCUMENT_TYPE_MAP))}."
            )
        identification_type = self.env['l10n_latam.identification.type'].sudo().search(
            [('l10n_co_document_code', '=', l10n_co_document_code)], limit=1,
        )
        if not identification_type:
            return None, (
                f"No existe un tipo de identificación configurado para el código "
                f"'{l10n_co_document_code}' (identification_type '{identification_type_code}')."
            )
        return identification_type, None

    def _ilimitum_find_or_create_partner(self, vals):
        """Crea o actualiza un cliente (persona natural o empresa) por tipo + número de documento.

        `vals` admite: identification_type, identification_number (obligatorios),
        customer_type ('natural_person'/'company'), verification_digit
        (obligatorio si identification_type='nit'), full_name/legal_name, email,
        phone, address ({street, city, state, country}), external_reference.

        Devuelve (partner, action, error_message), donde `action` es 'created' o
        'updated'. Solo uno de (partner, error_message) vendrá informado.
        """
        identification_type, error = self._ilimitum_resolve_document_type(vals.get('identification_type'))
        if error:
            return None, None, error

        number = self._ilimitum_normalize_number(vals.get('identification_number'))
        if not number:
            return None, None, "'identification_number' es obligatorio."

        is_nit = identification_type.l10n_co_document_code == 'rut'
        if is_nit:
            verification_digit = vals.get('verification_digit')
            if verification_digit in (None, ''):
                return None, None, (
                    "'verification_digit' es obligatorio cuando identification_type es 'nit'."
                )
            expected_dv = self.sudo()._get_verification_code(number)
            if expected_dv is False or str(expected_dv) != str(verification_digit).strip():
                return None, None, (
                    f"'verification_digit' ({verification_digit}) no coincide con el dígito "
                    f"de verificación calculado para el NIT '{number}'."
                )

        name = vals.get('legal_name') if vals.get('customer_type') == 'company' else vals.get('full_name')

        partner = self.sudo().search([
            ('l10n_latam_identification_type_id', '=', identification_type.id),
            ('vat', '=', number),
        ], limit=1)

        address_vals = self._ilimitum_prepare_address_vals(vals.get('address'))

        if partner:
            update_vals = {}
            if name:
                update_vals['name'] = name
            if vals.get('email'):
                update_vals['email'] = vals['email']
            if vals.get('phone'):
                update_vals['phone'] = vals['phone']
            if vals.get('external_reference'):
                update_vals['ilimitum_external_reference'] = vals['external_reference']
            update_vals.update(address_vals)
            if update_vals:
                partner.sudo().write(update_vals)
            return partner, 'updated', None

        if not name:
            field_label = 'legal_name' if vals.get('customer_type') == 'company' else 'full_name'
            return None, None, (
                f"'{field_label}' es obligatorio para crear el cliente: no existe ningún "
                f"contacto con documento '{number}' ({vals.get('identification_type')})."
            )

        create_vals = {
            'name': name,
            'l10n_latam_identification_type_id': identification_type.id,
            'vat': number,
            'email': vals.get('email') or False,
            'phone': vals.get('phone') or False,
            'company_type': 'company' if vals.get('customer_type') == 'company' else 'person',
            'ilimitum_external_reference': vals.get('external_reference') or False,
            'company_id': False,
        }
        create_vals.update(address_vals)

        try:
            partner = self.sudo().create(create_vals)
        except ValidationError as exc:
            return None, None, str(exc)

        return partner, 'created', None

    def _ilimitum_prepare_address_vals(self, address):
        """Mapea el objeto `address` del payload a los campos estándar de res.partner.

        Campos no reconocidos (país/estado sin match) se omiten en silencio: la
        dirección es opcional en el contrato.
        """
        if not isinstance(address, dict):
            return {}

        vals = {}
        if address.get('street'):
            vals['street'] = address['street']
        if address.get('city'):
            vals['city'] = address['city']

        country = self.env['res.country']
        if address.get('country'):
            country = self.env['res.country'].sudo().search(
                [('code', '=', address['country'].upper())], limit=1,
            )
            if country:
                vals['country_id'] = country.id

        if address.get('state') and country:
            state = self.env['res.country.state'].sudo().search([
                ('name', '=ilike', address['state']),
                ('country_id', '=', country.id),
            ], limit=1)
            if state:
                vals['state_id'] = state.id

        return vals
