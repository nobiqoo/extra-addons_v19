# -*- coding: utf-8 -*-

import hmac
import logging
from datetime import date as _date, datetime

import pytz

from odoo import fields, http
from odoo.http import request

_logger = logging.getLogger(__name__)


_MISSING = object()

SGFA_TIMEZONE = pytz.timezone('America/Bogota')

# Códigos de error de negocio para el 422 de creación de órdenes (acordados con cliente)
ERROR_CODE_VALIDATION = '200'
ERROR_CODE_CUSTOMER_NOT_FOUND = '201'
ERROR_CODE_PRODUCT_NOT_FOUND = '202'
ERROR_CODE_INVALID_COMPANY = '203'
ERROR_CODE_DUPLICATED_ORDER = '204'
ERROR_CODE_MISSING_INTEGRATION_USER = '205'
ERROR_CODE_ANALYTIC_ACCOUNT_NOT_FOUND = '206'
ERROR_CODE_PRIORITY = (
    ERROR_CODE_CUSTOMER_NOT_FOUND,
    ERROR_CODE_PRODUCT_NOT_FOUND,
    ERROR_CODE_ANALYTIC_ACCOUNT_NOT_FOUND,
)


def _require(payload, field, prefix=''):
    value = payload.get(field, _MISSING)
    if value is _MISSING or value is None or value == '':
        return None, f"{prefix}.{field} es obligatorio." if prefix else f"'{field}' es obligatorio."
    return value, None


def _json_error(message, errors=None, status=400, code_error=None):
    body = {'status': 'error'}
    if code_error:
        body['code_error'] = code_error
    body['message'] = message
    if errors:
        body['errors'] = errors
    return request.make_json_response(body, status=status)


def _parse_analytic_distribution(env, company, raw, lprefix):
    if raw in (None, '', [], {}):
        return {}, [], set()
    prefix = f'{lprefix}.analytic_distribution'
    if not isinstance(raw, list):
        return {}, [
            f"{prefix} debe ser una lista de objetos "
            f"{{analytic_account_id | analytic_account_code, percentage}}."
        ], set()

    errors, error_codes, distribution = [], set(), {}
    Account = env['account.analytic.account']
    company_domain = ['|', ('company_id', '=', False), ('company_id', '=', company.id)]
    for i, item in enumerate(raw):
        iprefix = f'{prefix}[{i}]'
        if not isinstance(item, dict):
            errors.append(f'{iprefix}: debe ser un objeto JSON.')
            continue

        raw_id = item.get('analytic_account_id')
        code = item.get('analytic_account_code')
        if raw_id in (None, '') and code in (None, ''):
            errors.append(f'{iprefix}: analytic_account_id o analytic_account_code es obligatorio.')
            continue

        percentage = item.get('percentage', _MISSING)
        if percentage is _MISSING or percentage is None or isinstance(percentage, bool):
            errors.append(f'{iprefix}.percentage es obligatorio.')
            continue
        try:
            percentage = float(percentage)
        except (TypeError, ValueError):
            errors.append(f'{iprefix}.percentage debe ser un valor numérico.')
            continue
        if not 0 < percentage <= 100:
            errors.append(f'{iprefix}.percentage debe ser mayor que 0 y máximo 100.')
            continue

        if raw_id not in (None, ''):
            try:
                if isinstance(raw_id, bool):
                    raise ValueError
                account_id = int(raw_id)
            except (TypeError, ValueError):
                errors.append(f'{iprefix}.analytic_account_id debe ser un número entero.')
                continue
            account = Account.search([('id', '=', account_id)] + company_domain, limit=1)
            if not account:
                errors.append(
                    f"{iprefix}.analytic_account_id: no existe una cuenta analítica con id '{account_id}' "
                    f"en la compañía '{company.name}'."
                )
                error_codes.add(ERROR_CODE_ANALYTIC_ACCOUNT_NOT_FOUND)
                continue
            if code not in (None, '') and account.code != str(code):
                errors.append(
                    f"{iprefix}.analytic_account_code: '{code}' no corresponde a la cuenta "
                    f"analítica con id '{account_id}'."
                )
                error_codes.add(ERROR_CODE_ANALYTIC_ACCOUNT_NOT_FOUND)
                continue
        else:
            account = Account.search([('code', '=', str(code))] + company_domain, limit=1)
            if not account:
                errors.append(
                    f"{iprefix}.analytic_account_code: no existe una cuenta analítica con código '{code}' "
                    f"en la compañía '{company.name}'."
                )
                error_codes.add(ERROR_CODE_ANALYTIC_ACCOUNT_NOT_FOUND)
                continue

        key = str(account.id)
        if key in distribution:
            errors.append(f"{iprefix}: la cuenta analítica '{account.display_name}' está repetida.")
            continue
        distribution[key] = percentage

    if not errors and sum(distribution.values()) > 100:
        errors.append(
            f'{prefix}: la suma de los porcentajes ({sum(distribution.values()):g} %) supera el 100 %.'
        )
    if errors:
        return {}, errors, error_codes
    return distribution, [], set()


def _analytic_distribution_response(env, distribution):
    """Expresa la distribución analítica de una línea como lista de cuentas con su porcentaje."""
    result = []
    for key, percentage in (distribution or {}).items():
        # Una clave puede combinar cuentas de varios planes ("12,34")
        for account in env['account.analytic.account'].browse(int(i) for i in str(key).split(',')):
            result.append({
                'analytic_account_id': account.id,
                'analytic_account_code': account.code or '',
                'percentage': percentage,
            })
    return result


def _json_success(data, status=201):
    return request.make_json_response({'status': 'success', 'data': data}, status=status)


def _authenticate():
    api_key_header = request.httprequest.headers.get('X-API-Key', '')
    if not api_key_header:
        return None, _json_error(
            'Autenticación requerida. Envíe el header X-API-Key: <clave>.',
            status=401,
        )

    enabled_companies = request.env['res.company'].sudo().search(
        [('sgfa_api_key', '!=', False)],
    )
    matched = next(
        (
            c for c in enabled_companies
            if c.sgfa_api_key
            and hmac.compare_digest(c.sgfa_api_key.encode(), api_key_header.encode())
        ),
        None,
    )
    if not matched:
        _logger.warning(
            "API SGFA: intento de acceso con API Key inválida desde %s",
            request.httprequest.remote_addr,
        )
        return None, _json_error('API Key inválida o no autorizada.', status=401)

    return matched, None



class SgfaServiceOrderController(http.Controller):
    """
    Endpoints REST para la integración con SGFA (Órdenes de Venta).
    Autenticación: Header HTTP  →  X-API-Key: <clave configurada en la compañía>

    --------------------------------------------------------
    GET /api/v1/sgfa/companies

    Respuesta exitosa (HTTP 200):
    {
        "status": "success",
        "data": [
            {"id": 9, "name": "RECONOCIMIENTO MEDICO GENERAL S.A.S", "vat": "900532596"},
            ...
        ]
    }

    --------------------------------------------------------------------
    POST /api/v1/sgfa/service-orders

    Payload (application/json):
    {
        "company_id": 9,                        // id interno de Odoo de la compañía destino (obligatorio)
        "orden_sgfa": "SGFA-2026-00123",         // identificador único de la Orden de Servicio en SGFA (obligatorio)
        "date_order": "2026-09-09",              // fecha de la Orden de Servicio, YYYY-MM-DD (opcional, por defecto hoy)
        "customer": {                            // datos del cliente (obligatorio)
            "vat": "900123456-1",                // NIT/VAT, usado para buscar o crear el res.partner (obligatorio)
            "name": "Nombre del cliente",         // obligatorio solo si el cliente no existe aún
            "email": "cliente@example.com",       // opcional
            "phone": "3001234567"                 // opcional
        },
        "lines": [                                // servicios autorizados (obligatorio, mínimo 1)
            {
                "default_code": "EM01",           // referencia interna del producto (obligatorio si no viene product_id)
                "product_id": 237,                 // id de product.product (obligatorio si no viene default_code)
                "quantity": 3,                     // cantidad autorizada (obligatorio)
                "description": "Examen médico de conducción",  // opcional, sobrescribe el nombre del producto en la línea
                "analytic_distribution": [         // opcional; si no viene, Odoo aplica las reglas analíticas
                    {"analytic_account_code": "RME", "percentage": 60},  // cuenta por código...
                    {"analytic_account_id": 107, "percentage": 40}       // ...o por id (si vienen ambos, manda el id)
                ]
            },
            ...
        ]
    }

    Respuesta exitosa (HTTP 201):
    {
        "status": "success",
        "data": {
            "id": 45,
            "name": "S00012",
            "orden_sgfa": "SGFA-2026-00123",
            "company_id": 9,
            "partner_id": 78,
            "state": "draft",
            "lines": [
                {"product_id": 237, "default_code": "EM01", "quantity": 3.0}
            ]
        }
    }

    Respuesta de error (HTTP 400/401/422/500):
    {
        "status": "error",
        "message": "Descripción general del error.",
        "errors": ["detalle 1", "detalle 2", ...]
    }
    """

    @http.route('/api/v1/sgfa/companies', type='http', auth='public',
        methods=['GET'],
        csrf=False,
        cors='*',
        save_session=False,
    )
    def get_sgfa_companies(self, **kwargs):
        """Lista las compañías habilitadas para la integración SGFA."""
        _, error = _authenticate()
        if error:
            return error

        enabled_companies = request.env['res.company'].sudo().search(
            [('sgfa_api_key', '!=', False)],
            order='name',
        )
        data = [
            {'id': company.id, 'name': company.name, 'vat': company.vat or ''}
            for company in enabled_companies
        ]
        return _json_success(data, status=200)

    @http.route(
        '/api/v1/sgfa/service-orders',
        type='http',
        auth='public',
        methods=['POST'],
        csrf=False,
        cors='*',
        save_session=False,
    )
    def create_sgfa_service_order(self, **kwargs):
        """Crea una Orden de Venta en Odoo a partir de una Orden de Servicio de SGFA."""
        _, error = _authenticate()
        if error:
            return error

        try:
            payload = request.get_json_data()
        except (ValueError, AttributeError):
            return _json_error('El cuerpo de la solicitud debe ser JSON válido (Content-Type: application/json).')

        if not isinstance(payload, dict):
            return _json_error('El cuerpo de la solicitud debe ser un objeto JSON.')

        errors = []
        error_codes = set()

        company_id, err = _require(payload, 'company_id')
        if err:
            errors.append(err)
            return _json_error(
                'Se encontraron errores de validación. No se creó ninguna Orden de Venta.',
                errors=errors,
                status=422,
                code_error=ERROR_CODE_VALIDATION,
            )

        try:
            company_id = int(company_id)
        except (TypeError, ValueError):
            return _json_error(
                'Se encontraron errores de validación. No se creó ninguna Orden de Venta.',
                errors=["'company_id' debe ser un número entero (id interno de Odoo)."],
                status=422,
                code_error=ERROR_CODE_VALIDATION,
            )

        company = request.env['res.company'].sudo().browse(company_id).exists()
        if not company or not company.sgfa_api_key:
            return _json_error(
                'Se encontraron errores de validación. No se creó ninguna Orden de Venta.',
                errors=[
                    f"'company_id' ({company_id}): no existe o no está habilitada para la integración SGFA. "
                    f"Consulte GET /api/v1/sgfa/companies para obtener el listado vigente."
                ],
                status=422,
                code_error=ERROR_CODE_INVALID_COMPANY,
            )

        integration_user = company.sgfa_user_id
        if not integration_user:
            return _json_error(
                'La compañía no tiene configurado el usuario de integración SGFA. No se creó ninguna Orden de Venta.',
                errors=[
                    f"'company_id' ({company_id}): falta configurar el Usuario de Integración SGFA "
                    f"en la compañía. Contacte al administrador de Odoo."
                ],
                status=422,
                code_error=ERROR_CODE_MISSING_INTEGRATION_USER,
            )

        env = request.env(
            user=integration_user.id,
            su=True,
            context=dict(request.env.context, allowed_company_ids=[company.id]),
        )

        orden_sgfa, err = _require(payload, 'orden_sgfa')
        if err:
            errors.append(err)
        elif orden_sgfa:
            existing = env['sale.order'].search([('orden_sgfa', '=', orden_sgfa)], limit=1)
            if existing:
                return _json_error(
                    f"La Orden de Servicio '{orden_sgfa}' ya fue integrada previamente.",
                    errors=[
                        f"orden_sgfa: ya existe la Orden de Venta '{existing.name}' "
                        f"(ID: {existing.id}) asociada a esta Orden de Servicio."
                    ],
                    status=422,
                    code_error=ERROR_CODE_DUPLICATED_ORDER,
                )

        date_order = payload.get('date_order')
        if date_order:
            try:
                local_now = datetime.now(SGFA_TIMEZONE)
                local_dt = SGFA_TIMEZONE.localize(
                    datetime.combine(_date.fromisoformat(str(date_order)), local_now.time().replace(microsecond=0))
                )
                date_order = fields.Datetime.to_string(local_dt.astimezone(pytz.utc).replace(tzinfo=None))
            except ValueError:
                errors.append("'date_order' tiene formato inválido. Use YYYY-MM-DD.")
                date_order = None

        customer = payload.get('customer')
        partner = None
        partner_create_vals = None
        if not isinstance(customer, dict):
            errors.append("'customer' es obligatorio y debe ser un objeto JSON.")
        else:
            partner_vat, err = _require(customer, 'vat', 'customer')
            if err:
                errors.append(err)
            else:
                partner = env['res.partner'].search(
                    ['|', ('company_id', '=', False), ('company_id', '=', company.id), ('vat', '=', partner_vat)],
                    limit=1,
                )
                if not partner:
                    partner_name, err = _require(customer, 'name', 'customer')
                    if err:
                        errors.append(
                            "customer.name es obligatorio para crear el cliente: no existe ningún "
                            f"res.partner con VAT '{partner_vat}'."
                        )
                        error_codes.add(ERROR_CODE_CUSTOMER_NOT_FOUND)
                    else:
                        partner_create_vals = {
                            'name': partner_name,
                            'vat': partner_vat,
                            'email': customer.get('email') or False,
                            'phone': customer.get('phone') or False,
                            'company_id': False,
                        }


        lines = payload.get('lines')
        prepared_lines = []
        if not isinstance(lines, list) or not lines:
            errors.append("'lines' es obligatorio y debe ser una lista no vacía.")
        else:
            codes = []
            product_ids = []
            line_refs = {}  # idx -> (default_code, product_id)
            for idx, line in enumerate(lines):
                if not isinstance(line, dict):
                    errors.append(f'lines[{idx}]: debe ser un objeto JSON.')
                    continue
                code = line.get('default_code')
                if code == '':
                    code = None
                raw_product_id = line.get('product_id')
                if raw_product_id == '':
                    raw_product_id = None
                if code is None and raw_product_id is None:
                    errors.append(f'lines[{idx}]: product_id o default_code es obligatorio.')
                    continue
                product_id = None
                if raw_product_id is not None:
                    try:
                        if isinstance(raw_product_id, bool):
                            raise ValueError
                        product_id = int(raw_product_id)
                    except (TypeError, ValueError):
                        errors.append(
                            f'lines[{idx}].product_id debe ser un número entero (id de product.product).'
                        )
                        continue
                    product_ids.append(product_id)
                if code is not None:
                    codes.append(code)
                line_refs[idx] = (code, product_id)

            products_by_code = {}
            products_by_id = {}
            company_domain = [
                '|', ('product_tmpl_id.company_id', '=', False), ('product_tmpl_id.company_id', '=', company.id),
            ]
            if codes:
                for product in env['product.product'].search([('default_code', 'in', codes)] + company_domain):
                    products_by_code.setdefault(product.default_code, product)
            if product_ids:
                for product in env['product.product'].search([('id', 'in', product_ids)] + company_domain):
                    products_by_id[product.id] = product

            for idx, line in enumerate(lines):
                if not isinstance(line, dict) or idx not in line_refs:
                    continue
                lprefix = f'lines[{idx}]'
                code, product_id = line_refs[idx]

                quantity = line.get('quantity', _MISSING)
                if quantity is _MISSING or quantity is None:
                    errors.append(f'{lprefix}.quantity es obligatorio.')
                    continue
                try:
                    quantity = float(quantity)
                except (TypeError, ValueError):
                    errors.append(f'{lprefix}.quantity debe ser un valor numérico.')
                    continue

                if product_id is not None:
                    product = products_by_id.get(product_id)
                    if not product:
                        errors.append(
                            f"{lprefix}.product_id: no existe ningún servicio con id '{product_id}' "
                            f"en la compañía '{company.name}'."
                        )
                        error_codes.add(ERROR_CODE_PRODUCT_NOT_FOUND)
                        continue
                    if code is not None and product.default_code != code:
                        errors.append(
                            f"{lprefix}.default_code: '{code}' no corresponde al servicio con id '{product_id}'."
                        )
                        error_codes.add(ERROR_CODE_PRODUCT_NOT_FOUND)
                        continue
                else:
                    product = products_by_code.get(code)
                    if not product:
                        errors.append(
                            f"{lprefix}.default_code: no existe ningún servicio con referencia interna "
                            f"'{code}' en la compañía '{company.name}'."
                        )
                        error_codes.add(ERROR_CODE_PRODUCT_NOT_FOUND)
                        continue

                analytic_distribution, analytic_errors, analytic_codes = _parse_analytic_distribution(
                    env, company, line.get('analytic_distribution'), lprefix,
                )
                if analytic_errors:
                    errors.extend(analytic_errors)
                    error_codes |= analytic_codes
                    continue

                line_vals = {
                    'product_id': product.id,
                    'product_uom_qty': quantity,
                    'name': line.get('description') or product.display_name,
                }
                if analytic_distribution:
                    line_vals['analytic_distribution'] = analytic_distribution
                prepared_lines.append(line_vals)


        if errors:
            code_error = next(
                (code for code in ERROR_CODE_PRIORITY if code in error_codes),
                ERROR_CODE_VALIDATION,
            )
            return _json_error(
                'Se encontraron errores de validación. No se creó ninguna Orden de Venta.',
                errors=errors,
                status=422,
                code_error=code_error,
            )

        try:
            if partner_create_vals:
                partner = env['res.partner'].create(partner_create_vals)

            order_vals = {
                'company_id': company.id,
                'partner_id': partner.id,
                'orden_sgfa': orden_sgfa,
                'user_id': integration_user.id,
                'order_line': [(0, 0, vals) for vals in prepared_lines],
            }
            if date_order:
                order_vals['date_order'] = date_order

            order = env['sale.order'].create(order_vals)
            # Guarda los cálculos pendientes como el usuario de integración (si no, quedan con el usuario público)
            env.flush_all()
        except Exception as exc:
            _logger.exception("Error al crear la Orden de Venta vía integración SGFA.")
            return _json_error(f'Error interno al crear la Orden de Venta: {exc}', status=500)

        return _json_success({
            'id': order.id,
            'name': order.name,
            'orden_sgfa': order.orden_sgfa,
            'company_id': order.company_id.id,
            'partner_id': order.partner_id.id,
            'state': order.state,
            'lines': [
                {
                    'product_id': line.product_id.id,
                    'default_code': line.product_id.default_code,
                    'quantity': line.product_uom_qty,
                    'analytic_distribution': _analytic_distribution_response(env, line.analytic_distribution),
                }
                for line in order.order_line
            ],
        }, status=201)
