# -*- coding: utf-8 -*-

from dateutil import relativedelta

from odoo import models, fields, api
from odoo.fields import Domain
from odoo.addons.rating.models.rating_data import RATING_LIMIT_MIN


class HelpdeskTeam(models.Model):
    _inherit = 'helpdesk.team'

    # ------------------------------------------------------------
    # Business Methods
    # ------------------------------------------------------------

    @api.model
    def retrieve_dashboard(self):
        user_uses_sla = self._check_sla_feature_enabled(check_user_has_group=True)

        HelpdeskTicket = self.env['helpdesk.ticket']
        show_demo = not bool(HelpdeskTicket.search([], limit=1))
        result = {
            'helpdesk_target_closed': self.env.user.helpdesk_target_closed,
            'helpdesk_target_rating': self.env.user.helpdesk_target_rating,
            'helpdesk_target_success': self.env.user.helpdesk_target_success,
            'today': {'sla_ticket_count': 0, 'count': 0, 'rating': 0, 'success': 0},
            '7days': {'sla_ticket_count': 0, 'count': 0, 'rating': 0, 'success': 0},
            'my_all': {'count': 0, 'hours': 0, 'failed': 0},
            'my_high': {'count': 0, 'hours': 0, 'failed': 0},
            'my_urgent': {'count': 0, 'hours': 0, 'failed': 0},
            'show_demo': show_demo,
            'rating_enable': False,
            'success_rate_enable': user_uses_sla
        }

        if show_demo:
            result.update({
                'my_all': {'count': 10, 'hours': 30, 'failed': 4},
                'my_high': {'count': 3, 'hours': 10, 'failed': 2},
                'my_urgent': {'count': 2, 'hours': 15, 'failed': 1},
                'today': {'count': 1, 'rating': 50, 'success': 50},
                '7days': {'count': 15, 'rating': 70, 'success': 80},
                'helpdesk_target_rating': 80,
                'helpdesk_target_success': 85,
                'helpdesk_target_closed': 85,
            })
            return result

        def _is_sla_failed(data):
            deadline = data.get('sla_deadline')
            sla_deadline = fields.Datetime.now() > deadline if deadline else False
            return sla_deadline or data.get('sla_reached_late')

        def add_to(ticket, key="my_all"):
            result[key]['count'] += 1
            result[key]['hours'] += ticket['open_hours']
            if _is_sla_failed(ticket):
                result[key]['failed'] += 1

        domain = ['|', ('user_id', '=', self.env.uid), ('escalated_to', '=', self.env.uid)]
        tickets = HelpdeskTicket.search_read(
            Domain.AND([
                domain,
                [('stage_id.fold', '=', False)]
            ]),
            ['sla_deadline', 'open_hours', 'sla_reached_late', 'priority']
        )
        for ticket in tickets:
            add_to(ticket, 'my_all')
            if ticket['priority'] == '2':
                add_to(ticket, 'my_high')
            if ticket['priority'] == '3':
                add_to(ticket, 'my_urgent')

        group_fields = []
        if user_uses_sla:
            group_fields = ['sla_reached_late', 'sla_reached']

        today = self._local_midnight_as_utc()
        tickets = HelpdeskTicket._read_group(domain + [('stage_id.fold', '=', True), ('close_date', '>=', today)], group_fields, ['__count'])
        for row in tickets:
            if not user_uses_sla:
                [count] = row
            else:
                sla_reached_late, sla_reached, count = row
                if sla_reached or sla_reached_late:
                    result['today']['sla_ticket_count'] += count
                    if not sla_reached_late:
                        result['today']['success'] += count
            result['today']['count'] += count

        dt = fields.Datetime.to_string((today - relativedelta.relativedelta(days=6)))
        tickets = HelpdeskTicket._read_group(domain + [('stage_id.fold', '=', True), ('close_date', '>=', dt)], group_fields, ['__count'])
        for row in tickets:
            if not user_uses_sla:
                [count] = row
            else:
                sla_reached_late, sla_reached, count = row
                if sla_reached or sla_reached_late:
                    result['7days']['sla_ticket_count'] += count
                    if not sla_reached_late:
                        result['7days']['success'] += count
            result['7days']['count'] += count

        result['today']['success'] = fields.Float.round(result['today']['success'] * 100 / (result['today']['sla_ticket_count'] or 1), 2)
        result['7days']['success'] = fields.Float.round(result['7days']['success'] * 100 / (result['7days']['sla_ticket_count'] or 1), 2)
        result['my_all']['hours'] = fields.Float.round(result['my_all']['hours'] / (result['my_all']['count'] or 1), 2)
        result['my_high']['hours'] = fields.Float.round(result['my_high']['hours'] / (result['my_high']['count'] or 1), 2)
        result['my_urgent']['hours'] = fields.Float.round(result['my_urgent']['hours'] / (result['my_urgent']['count'] or 1), 2)

        if self._check_rating_feature_enabled(check_user_has_group=True):
            result['rating_enable'] = True
            # rating of today
            domain = [('user_id', '=', self.env.uid)]
            one_week_before = today - relativedelta.relativedelta(weeks=1)
            helpdesk_ratings = self.env['rating.rating'].search([
                ('res_model', '=', 'helpdesk.ticket'),
                ('res_id', '!=', False),
                ('write_date', '>', fields.Datetime.to_string(one_week_before)),
                ('write_date', '<=', fields.Date.today()),
                ('rating', '>=', RATING_LIMIT_MIN),
                ('consumed', '=', True),
            ])
            tickets = HelpdeskTicket.search([('id', 'in', helpdesk_ratings.mapped('res_id')), '|', ('user_id', '=', self.env.uid), ('escalated_to', '=', self.env.uid)])
            today_rating_stat = {'count': 0.0, 'score': 0.0}
            rating_stat = {**today_rating_stat}
            for rating in helpdesk_ratings:
                if rating.res_id not in tickets.ids:
                    continue
                if rating.write_date >= today:
                    today_rating_stat['count'] += 1
                    today_rating_stat['score'] += rating.rating
                rating_stat['score'] += rating.rating
                rating_stat['count'] += 1

            avg = lambda d: fields.Float.round(d['score'] / d['count'] if d['count'] > 0 else 0.0, 2) * 20

            result['today']['rating'] = avg(today_rating_stat)
            result['7days']['rating'] = avg(rating_stat)
        return result