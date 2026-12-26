# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .ff_tools import haversine_m

VISIT_STATES = [
    ('planned', 'Planeada'),
    ('in_progress', 'En curso'),
    ('done', 'Realizada'),
    ('not_done', 'No realizada'),
    ('cancelled', 'Cancelada'),
]

PHOTO_STAGES = [
    ('checkin', 'Check-in'),
    ('before', 'Cómo encontré el punto'),
    ('after', 'Cómo entregué el punto'),
    ('stockout', 'Agotado'),
    ('not_done', 'Visita no realizada'),
    ('other', 'Otra'),
]


class FfVisit(models.Model):
    _name = 'ff.visit'
    _description = 'Visita de campo'
    _inherit = ['mail.thread']
    _order = 'planned_date desc, sequence, id'

    name = fields.Char(string='Visita', compute='_compute_name', store=True)
    route_id = fields.Many2one('ff.route', string='Rutero', ondelete='set null', index=True)
    field_user_id = fields.Many2one(
        'ff.field.user', string='Responsable', required=True, index=True, ondelete='restrict', tracking=True)
    supervisor_id = fields.Many2one(related='field_user_id.supervisor_id', string='Supervisor', store=True)
    partner_id = fields.Many2one(
        'res.partner', string='Punto de venta', required=True, index=True,
        domain="[('ff_is_pos', '=', True)]", ondelete='restrict')
    customer_id = fields.Many2one(
        related='partner_id.commercial_partner_id', string='Cliente', store=True)
    planned_date = fields.Date(string='Fecha planeada', required=True, index=True, tracking=True)
    sequence = fields.Integer(default=10)
    state = fields.Selection(VISIT_STATES, string='Estado', default='planned', required=True, tracking=True)
    is_unplanned = fields.Boolean(string='No programada', readonly=True)
    company_id = fields.Many2one(
        'res.company', string='Compañía', required=True, default=lambda self: self.env.company)

    # Check-in
    checkin_time = fields.Datetime(string='Hora de check-in', readonly=True)
    checkin_lat = fields.Float(string='Latitud check-in', digits=(10, 7), readonly=True)
    checkin_lng = fields.Float(string='Longitud check-in', digits=(10, 7), readonly=True)
    checkin_accuracy = fields.Float(string='Precisión check-in (m)', digits=(10, 1), readonly=True)
    checkin_distance_m = fields.Float(
        string='Distancia al punto (m)', digits=(10, 1), readonly=True,
        help="Distancia entre el check-in y la ubicación planeada, calculada en Odoo.")
    checkin_distance_app_m = fields.Float(
        string='Distancia según la app (m)', digits=(10, 1), readonly=True,
        help="Distancia que calculó el teléfono sin red con las coordenadas que tenía descargadas.")
    checkin_low_accuracy = fields.Boolean(string='Baja precisión', readonly=True)
    out_of_geofence = fields.Boolean(string='Fuera de geocerca', readonly=True, tracking=True)

    # Check-out
    checkout_time = fields.Datetime(string='Hora de check-out', readonly=True)
    checkout_lat = fields.Float(string='Latitud check-out', digits=(10, 7), readonly=True)
    checkout_lng = fields.Float(string='Longitud check-out', digits=(10, 7), readonly=True)
    checkout_accuracy = fields.Float(string='Precisión check-out (m)', digits=(10, 1), readonly=True)
    checkout_distance_m = fields.Float(string='Distancia al salir (m)', digits=(10, 1), readonly=True)
    duration_min = fields.Integer(string='Duración (min)', readonly=True)

    # No realizada
    not_done_reason_id = fields.Many2one(
        'ff.reason', string='Motivo de no realizada', domain="[('kind', '=', 'not_done')]", readonly=True)
    not_done_note = fields.Text(string='Observación', readonly=True)
    not_done_time = fields.Datetime(string='Hora del reporte', readonly=True)
    not_done_lat = fields.Float(string='Latitud del reporte', digits=(10, 7), readonly=True)
    not_done_lng = fields.Float(string='Longitud del reporte', digits=(10, 7), readonly=True)

    # Antifraude y revisión
    is_suspicious = fields.Boolean(string='Sospechosa', readonly=True, tracking=True)
    suspicious_reason = fields.Char(string='Motivo de la alerta', readonly=True)
    clock_skew_s = fields.Integer(
        string='Desfase de reloj (s)', readonly=True,
        help="Diferencia entre el reloj del teléfono y el del servidor al sincronizar.")
    received_at = fields.Datetime(string='Recibida en Odoo', readonly=True)
    needs_review = fields.Boolean(
        string='Por revisar', compute='_compute_needs_review', store=True)
    review_state = fields.Selection([
        ('pending', 'Pendiente'),
        ('approved', 'Aprobada'),
        ('rejected', 'Rechazada'),
    ], string='Revisión', copy=False, tracking=True)
    review_comment = fields.Text(string='Comentario de revisión', copy=False)

    photo_ids = fields.One2many('ff.visit.photo', 'visit_id', string='Fotos')
    photo_before_ids = fields.One2many(
        'ff.visit.photo', 'visit_id', string='Antes', domain=[('stage', 'in', ('checkin', 'before'))])
    photo_after_ids = fields.One2many(
        'ff.visit.photo', 'visit_id', string='Después', domain=[('stage', '=', 'after')])
    photo_count = fields.Integer(string='Cantidad de fotos', compute='_compute_photo_count')
    answer_ids = fields.One2many('ff.visit.answer', 'visit_id', string='Respuestas')
    stockout_ids = fields.One2many('ff.stockout', 'visit_id', string='Agotados')
    replenishment_ids = fields.One2many('ff.replenishment', 'visit_id', string='Órdenes de surtido')

    @api.depends('partner_id', 'planned_date')
    def _compute_name(self):
        for visit in self:
            visit.name = '%s · %s' % (
                visit.partner_id.display_name or '', fields.Date.to_string(visit.planned_date) or '')

    @api.depends('out_of_geofence', 'is_suspicious', 'is_unplanned', 'review_state')
    def _compute_needs_review(self):
        for visit in self:
            flagged = visit.out_of_geofence or visit.is_suspicious or visit.is_unplanned
            visit.needs_review = flagged and visit.review_state in (False, 'pending')

    @api.depends('photo_ids')
    def _compute_photo_count(self):
        for visit in self:
            visit.photo_count = len(visit.photo_ids)

    # ------------------------------------------------------------------
    # Registro desde la app
    # ------------------------------------------------------------------
    def _distance_to_point(self, lat, lng):
        """Distancia en metros al punto planeado, o False si el punto no tiene ubicación."""
        self.ensure_one()
        partner = self.partner_id
        if not partner.ff_has_location:
            return False
        return haversine_m(lat, lng, partner.partner_latitude, partner.partner_longitude)

    def _flag_suspicious(self, reason):
        for visit in self:
            reasons = [r for r in (visit.suspicious_reason or '').split(' · ') if r]
            if reason not in reasons:
                reasons.append(reason)
            visit.write({
                'is_suspicious': True,
                'suspicious_reason': ' · '.join(reasons)[:250],
                'review_state': visit.review_state or 'pending',
            })

    # ------------------------------------------------------------------
    # Acciones en Odoo
    # ------------------------------------------------------------------
    def action_cancel(self):
        if self.filtered(lambda v: v.state not in ('planned', 'cancelled')):
            raise UserError(_("Solo se pueden cancelar visitas planeadas."))
        self.write({'state': 'cancelled'})
        return True

    def action_reset_planned(self):
        self.filtered(lambda v: v.state == 'cancelled').write({'state': 'planned'})
        return True

    def action_review_approve(self):
        self.write({'review_state': 'approved'})
        return True

    def action_review_reject(self):
        self.write({'review_state': 'rejected'})
        return True

    def action_open_map(self):
        """Abre en Google Maps el punto del check-in frente al punto planeado."""
        self.ensure_one()
        partner = self.partner_id
        if self.checkin_lat or self.checkin_lng:
            url = 'https://www.google.com/maps/dir/?api=1&origin=%s,%s&destination=%s,%s' % (
                partner.partner_latitude, partner.partner_longitude, self.checkin_lat, self.checkin_lng)
        else:
            url = 'https://www.google.com/maps/search/?api=1&query=%s,%s' % (
                partner.partner_latitude, partner.partner_longitude)
        return {'type': 'ir.actions.act_url', 'url': url, 'target': 'new'}

    @api.ondelete(at_uninstall=False)
    def _unlink_except_registered(self):
        if self.filtered(lambda v: v.state not in ('planned', 'cancelled')):
            raise UserError(_("No se pueden eliminar visitas con registros de campo."))


class FfVisitPhoto(models.Model):
    _name = 'ff.visit.photo'
    _description = 'Foto de la visita'
    _order = 'taken_at, id'

    visit_id = fields.Many2one('ff.visit', string='Visita', required=True, ondelete='cascade', index=True)
    stage = fields.Selection(PHOTO_STAGES, string='Etapa', required=True, default='other')
    image = fields.Image(string='Foto', max_width=1920, max_height=1920, required=True)
    lat = fields.Float(string='Latitud', digits=(10, 7))
    lng = fields.Float(string='Longitud', digits=(10, 7))
    taken_at = fields.Datetime(string='Tomada')
    from_gallery = fields.Boolean(
        string='Sin cámara directa',
        help="El teléfono no permitió tomar la foto dentro de la app y se usó el selector del sistema.")
    uuid = fields.Char(string='UUID', required=True, copy=False, index=True)
    origin_field_user_id = fields.Many2one('ff.field.user', string='Registrada por', ondelete='set null')

    _uuid_uniq = models.Constraint('unique(uuid)', 'La foto ya fue recibida.')
