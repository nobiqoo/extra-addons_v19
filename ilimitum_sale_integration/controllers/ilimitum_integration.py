# -*- coding: utf-8 -*-

import hmac
import logging
from datetime import date as _date, datetime, time

import pytz

from odoo import http
from odoo.http import request

_logger = logging.getLogger(__name__)

_MISSING = object()

# Códigos de error de negocio para el 422 de creación de órdenes (enviados por correo)
ERROR_CODE_VALIDATION = '200'
ERROR_CODE_CUSTOMER_NOT_FOUND = '201'
ERROR_CODE_PRODUCT_NOT_FOUND = '202'
ERROR_CODE_INVALID_POINT_OF_SALE = '203'
ERROR_CODE_ANALYTIC_ACCOUNT_NOT_FOUND = '204'
# Si una solicitud trae varios errores, se reporta el primero según esta prioridad
ERROR_CODE_PRIORITY = (
    ERROR_CODE_CUSTOMER_NOT_FOUND,
    ERROR_CODE_PRODUCT_NOT_FOUND,
    ERROR_CODE_INVALID_POINT_OF_SALE,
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


def _json_success(data, status=201):
    return request.make_json_response({'status': 'success', 'data': data}, status=status)


def _authenticate():
    """Valida el header X-API-Key contra las compañías con `ilimitum_api_key` configurada.

    Devuelve (company, error_response). Solo uno de los dos vendrá informado.

    También acepta la clave como query string (`?api_key=...`) exclusivamente
    como conveniencia para pruebas manuales desde un navegador, donde un
    header personalizado como X-API-Key dispara un preflight CORS que Odoo no
    autoriza (`odoo/http.py` responde el preflight con una lista fija de
    headers permitidos que no incluye X-API-Key). El sistema de Ilimitum
    (servidor-a-servidor) no se ve afectado por CORS y debe seguir usando el
    header documentado. No usar el query string en producción: queda
    registrado en logs de acceso/proxies.
    """
    api_key_header = (
        request.httprequest.headers.get('X-API-Key', '')
        or request.httprequest.args.get('api_key', '')
    )
    if not api_key_header:
        return None, _json_error(
            'Autenticación requerida. Envíe el header X-API-Key: <clave>.',
            status=401,
        )

    enabled_companies = request.env['res.company'].sudo().search(
        [('ilimitum_api_key', '!=', False)],
    )
    matched = next(
        (
            c for c in enabled_companies
            if c.ilimitum_api_key
            and hmac.compare_digest(c.ilimitum_api_key.encode(), api_key_header.encode())
        ),
        None,
    )
    if not matched:
        _logger.warning(
            "API Ilimitum: intento de acceso con API Key inválida desde %s",
            request.httprequest.remote_addr,
        )
        return None, _json_error('API Key inválida o no autorizada.', status=401)

    return matched, None


def _integration_env(company):
    """Entorno con permisos elevados que actúa como el usuario de integración.

    Mantiene `su=True` (las rutas son públicas) pero con el uid del usuario
    configurado en la compañía, de modo que `create_uid`, el vendedor
    (`user_id`) y el chatter queden a su nombre y no a nombre del público.
    Si la compañía no tiene usuario configurado, se conserva el
    comportamiento anterior.
    """
    user = company.sudo().ilimitum_integration_user_id
    if not user or not user.active:
        return request.env(su=True)
    return request.env(
        user=user.id,
        su=True,
        context=dict(request.env.context, allowed_company_ids=[company.id]),
    )


def _local_noon_as_utc(order_date, env, company):
    """Convierte `YYYY-MM-DD` (fecha local) a las 12:00 locales, expresadas en UTC.

    Odoo guarda `date_order` en UTC. Si se enviara la fecha sola quedaría a las
    00:00 UTC, que en Colombia (UTC-5) se ve como el día anterior a las 19:00.
    Se usa el mediodía para que la fecha no cambie de día en pantalla.
    Zona: la del usuario de integración, luego la del contacto de la compañía
    y, por defecto, America/Bogota.
    """
    tz_name = (
        env.user.tz
        if env.user != env.ref('base.public_user', raise_if_not_found=False)
        else False
    ) or company.partner_id.tz or 'America/Bogota'
    try:
        tz = pytz.timezone(tz_name)
    except pytz.UnknownTimeZoneError:
        tz = pytz.timezone('America/Bogota')
    local_noon = datetime.combine(_date.fromisoformat(str(order_date)), time(12, 0))
    return tz.localize(local_noon).astimezone(pytz.utc).replace(tzinfo=None)


def _parse_analytic_distribution(env, company, raw, lprefix):
    """Convierte `lines[].analytic_distribution` al formato JSON de Odoo.

    Entrada: lista de objetos `{analytic_account_id | analytic_account_code, percentage}`.
    Salida: `(distribution, errors, error_codes)` donde `distribution` es el dict
    `{"<account_id>": porcentaje}` que espera `sale.order.line.analytic_distribution`
    (vacío si no se envió nada).
    """
    if raw in (None, '', [], {}):
        return {}, [], set()
    prefix = f'{lprefix}.analytic_distribution'
    if not isinstance(raw, list):
        return {}, [
            f"{prefix} debe ser una lista de objetos "
            f"{{analytic_account_id | analytic_account_code, percentage}}."
        ], set()

    errors, error_codes, distribution = [], set(), {}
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

        Account = env['account.analytic.account']
        account = Account.browse()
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
                    f"{iprefix}.analytic_account_id: no existe una cuenta analítica con id '{account_id}'."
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
                    f"{iprefix}.analytic_account_code: no existe una cuenta analítica con código '{code}'."
                )
                error_codes.add(ERROR_CODE_ANALYTIC_ACCOUNT_NOT_FOUND)
                continue

        key = str(account.id)
        if key in distribution:
            errors.append(f"{iprefix}: la cuenta analítica '{account.display_name}' está repetida.")
            continue
        distribution[key] = percentage

    if errors:
        return {}, errors, error_codes
    return distribution, [], set()


def _customer_response_data(vals, partner, action):
    name = partner.name
    return {
        'external_reference': vals.get('external_reference'),
        'customer_id': partner.id,
        'action': action,
        'identification_number': partner.vat,
        'full_name': name,
    }


def _order_response_data(order):
    return {
        'external_reference': order.ilimitum_external_reference,
        'order_id': order.id,
        'order_number': order.name,
        'order_status': 'pending_payment',
        'total_amount': order.amount_total,
        'customer': {
            'identification_number': order.partner_id.vat,
            'full_name': order.partner_id.name,
        },
    }


class IlimitumIntegrationController(http.Controller):
    """
    Endpoints REST para la integración con el sistema propio de Ilimitum
    (Clientes y Órdenes de Venta para recaudo en Punto de Venta).
    Autenticación: Header HTTP  →  X-API-Key: <clave configurada en la compañía>
    La clave determina la compañía de la solicitud; el `point_of_sale`
    enviado en la orden debe pertenecer a esa misma compañía.

    Ver `integracion_pos_clientes_ordenes.md` para el contrato completo
    (campos, ejemplos de payload/respuesta) ya compartido con el cliente.
    """

    @http.route(
        '/api/v1/ilimitum/customers',
        type='http',
        auth='public',
        methods=['POST'],
        csrf=False,
        cors='*',
        save_session=False,
    )
    def upsert_customer(self, **kwargs):
        """Crea o actualiza un cliente a partir de los datos del sistema de Ilimitum."""
        company, error = _authenticate()
        if error:
            return error

        try:
            payload = request.get_json_data()
        except (ValueError, AttributeError):
            return _json_error('El cuerpo de la solicitud debe ser JSON válido (Content-Type: application/json).')

        if not isinstance(payload, dict):
            return _json_error('El cuerpo de la solicitud debe ser un objeto JSON.')

        errors = []
        identification_type, err = _require(payload, 'identification_type')
        if err:
            errors.append(err)
        identification_number, err = _require(payload, 'identification_number')
        if err:
            errors.append(err)
        customer_type, err = _require(payload, 'customer_type')
        if err:
            errors.append(err)
        elif customer_type not in ('natural_person', 'company'):
            errors.append("'customer_type' debe ser 'natural_person' o 'company'.")

        if errors:
            return _json_error(
                'Se encontraron errores de validación.',
                errors=errors,
                status=422,
            )

        env = _integration_env(company)
        partner, action, error_message = env['res.partner']._ilimitum_find_or_create_partner(payload)
        if error_message:
            return _json_error(
                'Se encontraron errores de validación.',
                errors=[error_message],
                status=422,
            )

        return _json_success(
            _customer_response_data(payload, partner, action),
            status=201 if action == 'created' else 200,
        )

    @http.route(
        '/api/v1/ilimitum/sales-orders',
        type='http',
        auth='public',
        methods=['POST'],
        csrf=False,
        cors='*',
        save_session=False,
    )
    def create_sales_order(self, **kwargs):
        """Crea una Orden de Venta pendiente de recaudo a partir de una solicitud de Ilimitum."""
        company, error = _authenticate()
        if error:
            return error

        try:
            payload = request.get_json_data()
        except (ValueError, AttributeError):
            return _json_error('El cuerpo de la solicitud debe ser JSON válido (Content-Type: application/json).')

        if not isinstance(payload, dict):
            return _json_error('El cuerpo de la solicitud debe ser un objeto JSON.')

        env = _integration_env(company)

        errors = []
        error_codes = set()

        external_reference, err = _require(payload, 'external_reference')
        if err:
            errors.append(err)
        elif external_reference:
            existing = env['sale.order'].search([
                ('ilimitum_external_reference', '=', external_reference),
                ('company_id', '=', company.id),
            ], limit=1)
            if existing:
                # Reintento idempotente: se devuelve la orden ya existente, sin error.
                return _json_success(_order_response_data(existing), status=200)

        order_date, err = _require(payload, 'order_date')
        if err:
            errors.append(err)
        elif order_date:
            try:
                _date.fromisoformat(str(order_date))
            except ValueError:
                errors.append("'order_date' tiene formato inválido. Use YYYY-MM-DD.")
                order_date = None

        point_of_sale_id, err = _require(payload, 'point_of_sale')
        pos_config = env['pos.config'].browse()
        if err:
            errors.append(err)
        else:
            try:
                point_of_sale_id = int(point_of_sale_id)
            except (TypeError, ValueError):
                errors.append("'point_of_sale' debe ser un número entero (id interno de Odoo).")
            else:
                pos_config = env['pos.config'].browse(point_of_sale_id).exists()
                if not pos_config:
                    errors.append(f"'point_of_sale' ({point_of_sale_id}): no existe ningún Punto de Venta con ese id.")
                    error_codes.add(ERROR_CODE_INVALID_POINT_OF_SALE)
                elif pos_config.company_id != company:
                    error_codes.add(ERROR_CODE_INVALID_POINT_OF_SALE)
                    errors.append(
                        f"'point_of_sale' ({point_of_sale_id}): no pertenece a la compañía "
                        f"autenticada con esta API Key."
                    )
                    pos_config = env['pos.config'].browse()

        customer_payload = payload.get('customer')
        partner = env['res.partner'].browse()
        if not isinstance(customer_payload, dict):
            errors.append("'customer' es obligatorio y debe ser un objeto JSON.")
        else:
            customer_identification_type, err = _require(customer_payload, 'identification_type', 'customer')
            if err:
                errors.append(err)
            customer_identification_number, err = _require(customer_payload, 'identification_number', 'customer')
            if err:
                errors.append(err)
            if customer_identification_type and customer_identification_number:
                identification_type, type_error = env['res.partner']._ilimitum_resolve_document_type(
                    customer_identification_type,
                )
                if type_error:
                    errors.append(type_error)
                else:
                    number = env['res.partner']._ilimitum_normalize_number(customer_identification_number)
                    partner = env['res.partner'].sudo().search([
                        ('l10n_latam_identification_type_id', '=', identification_type.id),
                        ('vat', '=', number),
                    ], limit=1)
                    if not partner:
                        errors.append(
                            f"No existe un cliente con identificación '{customer_identification_number}'. "
                            f"Cree el cliente antes de enviar la orden."
                        )
                        error_codes.add(ERROR_CODE_CUSTOMER_NOT_FOUND)

        lines = payload.get('lines')
        prepared_lines = []
        if not isinstance(lines, list) or not lines:
            errors.append("'lines' es obligatorio y debe ser una lista no vacía.")
        else:
            # El producto de cada línea se identifica por `product_id`
            # (product.product.id) o por `product_code` (product.product.default_code).
            # Si llegan ambos, `product_id` manda y `product_code` debe coincidir.
            codes = []
            product_ids = []
            line_refs = {}  # idx -> (product_code, product_id)
            for idx, line in enumerate(lines):
                if not isinstance(line, dict):
                    errors.append(f'lines[{idx}]: debe ser un objeto JSON.')
                    continue
                code = line.get('product_code')
                if code == '':
                    code = None
                raw_product_id = line.get('product_id')
                if raw_product_id == '':
                    raw_product_id = None
                if code is None and raw_product_id is None:
                    errors.append(f'lines[{idx}]: product_id o product_code es obligatorio.')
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
            if (codes or product_ids) and pos_config:
                company_domain = [
                    '|', ('product_tmpl_id.company_id', '=', False),
                    ('product_tmpl_id.company_id', '=', pos_config.company_id.id),
                ]
                if codes:
                    for product in env['product.product'].search(
                        [('default_code', 'in', codes)] + company_domain
                    ):
                        products_by_code.setdefault(product.default_code, product)
                if product_ids:
                    for product in env['product.product'].search(
                        [('id', 'in', product_ids)] + company_domain
                    ):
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

                unit_price = line.get('unit_price')
                if unit_price is not None:
                    try:
                        unit_price = float(unit_price)
                    except (TypeError, ValueError):
                        errors.append(f'{lprefix}.unit_price debe ser un valor numérico.')
                        continue

                discount = line.get('discount', 0) or 0
                try:
                    discount = float(discount)
                except (TypeError, ValueError):
                    errors.append(f'{lprefix}.discount debe ser un valor numérico.')
                    continue

                analytic_distribution, analytic_errors, analytic_codes = _parse_analytic_distribution(
                    env, company, line.get('analytic_distribution'), lprefix,
                )
                if analytic_errors:
                    errors.extend(analytic_errors)
                    error_codes |= analytic_codes
                    continue

                if pos_config:
                    if product_id is not None:
                        product = products_by_id.get(product_id)
                        if not product:
                            errors.append(
                                f"{lprefix}.product_id: no existe un producto con id '{product_id}'."
                            )
                            error_codes.add(ERROR_CODE_PRODUCT_NOT_FOUND)
                            continue
                        if code is not None and product.default_code != code:
                            errors.append(
                                f"{lprefix}.product_code: '{code}' no corresponde al producto con "
                                f"id '{product_id}'."
                            )
                            error_codes.add(ERROR_CODE_PRODUCT_NOT_FOUND)
                            continue
                    else:
                        product = products_by_code.get(code)
                        if not product:
                            errors.append(
                                f"{lprefix}.product_code: no existe un producto con código '{code}'."
                            )
                            error_codes.add(ERROR_CODE_PRODUCT_NOT_FOUND)
                            continue
                else:
                    product = None

                line_vals = {
                    'product_id': product.id if product else False,
                    'product_uom_qty': quantity,
                    'name': line.get('description') or (
                        product.display_name if product else (code or product_id)
                    ),
                    'discount': discount,
                }
                if analytic_distribution:
                    line_vals['analytic_distribution'] = analytic_distribution
                if unit_price is not None:
                    # Sentinel que nunca coincide con una tarifa real: obliga a
                    # sale.order.line._compute_price_unit (has_manual_price) a
                    # respetar el precio enviado por Ilimitum en vez de
                    # recalcularlo con la lista de precios.
                    line_vals['price_unit'] = unit_price
                    line_vals['technical_price_unit'] = -1.0
                prepared_lines.append(line_vals)

        if errors:
            code_error = next(
                (code for code in ERROR_CODE_PRIORITY if code in error_codes),
                ERROR_CODE_VALIDATION,
            )
            return _json_error(
                'Se encontraron errores de validación. No se creó la orden.',
                errors=errors,
                status=422,
                code_error=code_error,
            )

        try:
            order_vals = {
                'company_id': pos_config.company_id.id,
                'partner_id': partner.id,
                'pos_config_id': pos_config.id,
                'ilimitum_external_reference': external_reference,
                'note': payload.get('notes') or False,
                'order_line': [(0, 0, vals) for vals in prepared_lines],
            }
            if order_date:
                order_vals['date_order'] = _local_noon_as_utc(order_date, env, company)

            order = env['sale.order'].create(order_vals)
        except Exception as exc:
            _logger.exception("Error al crear la Orden de Venta vía integración Ilimitum.")
            return _json_error(f'Error interno al crear la Orden de Venta: {exc}', status=500)

        return _json_success(_order_response_data(order), status=201)

    @http.route(
        '/api/v1/ilimitum/sales-orders/<string:external_reference>',
        type='http',
        auth='public',
        methods=['GET'],
        csrf=False,
        cors='*',
        save_session=False,
    )
    def get_sales_order_status(self, external_reference, **kwargs):
        """Consulta el estado de recaudo de una Orden de Venta creada por esta integración."""
        company, error = _authenticate()
        if error:
            return error

        env = request.env(su=True)
        order = env['sale.order'].search([('ilimitum_external_reference', '=', external_reference)], limit=1)
        if not order or order.company_id != company:
            # No se distingue "no existe" de "existe pero es de otra compañía":
            # evita confirmar la existencia de la orden a una API Key ajena.
            return _json_error(
                f"No existe ninguna orden con external_reference '{external_reference}'.",
                status=404,
            )

        order_status = 'pending_payment'
        paid_at = False
        payment_method = False

        if order.state == 'cancel':
            order_status = 'cancelled'
        else:
            pos_order_lines = env['pos.order.line'].sudo().search([
                ('sale_order_line_id', 'in', order.order_line.ids),
            ])
            pos_orders = pos_order_lines.mapped('order_id').filtered(lambda o: o.state in ('paid', 'done'))
            if pos_orders:
                order_status = 'paid'
                pos_order = pos_orders[:1]
                paid_at = pos_order.date_order
                payment = pos_order.payment_ids[:1]
                payment_method = payment.payment_method_id.name if payment else False

        return _json_success({
            'external_reference': order.ilimitum_external_reference,
            'order_number': order.name,
            'order_status': order_status,
            'paid_at': paid_at,
            'payment_method': payment_method,
            'total_amount': order.amount_total,
        }, status=200)
