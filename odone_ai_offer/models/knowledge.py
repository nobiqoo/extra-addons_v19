from odoo import fields, models


class OdoneOfferKnowledge(models.Model):
    _name = "odone.offer.knowledge"
    _description = "Base de conocimiento para ofertas con IA"
    _order = "sequence, id"

    name = fields.Char("Título", required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    kind = fields.Selection(
        [("quienes_somos", "Quiénes somos"), ("politica", "Política / condición estándar"),
         ("catalogo", "Catálogo de módulos y desarrollos"), ("precios", "Referencia de precios"),
         ("otro", "Otro")], string="Tipo", default="politica", required=True)
    content = fields.Text("Contenido", required=True)


class OdoneOfferClientLogo(models.Model):
    _name = "odone.offer.client.logo"
    _description = "Logo de cliente de referencia"
    _order = "sequence, id"

    name = fields.Char("Cliente", required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    image = fields.Image("Logo", max_width=512, max_height=512, required=True)
