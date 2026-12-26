# -*- coding: utf-8 -*-
# from odoo import http


# class HelpdeskOdone(http.Controller):
#     @http.route('/helpdesk_odone/helpdesk_odone', auth='public')
#     def index(self, **kw):
#         return "Hello, world"

#     @http.route('/helpdesk_odone/helpdesk_odone/objects', auth='public')
#     def list(self, **kw):
#         return http.request.render('helpdesk_odone.listing', {
#             'root': '/helpdesk_odone/helpdesk_odone',
#             'objects': http.request.env['helpdesk_odone.helpdesk_odone'].search([]),
#         })

#     @http.route('/helpdesk_odone/helpdesk_odone/objects/<model("helpdesk_odone.helpdesk_odone"):obj>', auth='public')
#     def object(self, obj, **kw):
#         return http.request.render('helpdesk_odone.object', {
#             'object': obj
#         })

