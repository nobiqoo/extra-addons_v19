# -*- coding: utf-8 -*-
import base64
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase, new_test_user


@tagged('post_install', '-at_install')
class TestSafraTravel(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True, mail_notrack=True))
        cls.traveler = new_test_user(cls.env, 'test_st_viajero_telas', groups='safra_travel.group_travel_user')
        cls.other = new_test_user(cls.env, 'test_st_viajero_persianas', groups='safra_travel.group_travel_user')
        cls.boss = new_test_user(cls.env, 'test_st_jefe_telas', groups='safra_travel.group_travel_manager')
        cls.boss_other = new_test_user(cls.env, 'test_st_jefe_persianas', groups='safra_travel.group_travel_manager')
        cls.purchase = new_test_user(cls.env, 'test_st_compras', groups='safra_travel.group_travel_purchase')
        cls.finance = new_test_user(cls.env, 'test_st_financiera', groups='safra_travel.group_travel_finance')
        cls.team = cls.env['crm.team'].create({'name': 'Telas', 'user_id': cls.boss.id})
        cls.team_other = cls.env['crm.team'].create({'name': 'Persianas', 'user_id': cls.boss_other.id})
        cls.env['crm.team.member'].create({'crm_team_id': cls.team.id, 'user_id': cls.traveler.id})
        cls.env['crm.team.member'].create({'crm_team_id': cls.team_other.id, 'user_id': cls.other.id})
        cls.employee = cls.env['hr.employee'].create({
            'name': 'Viajero Telas', 'user_id': cls.traveler.id, 'work_email': 'telas@example.com'})
        cls.employee_other = cls.env['hr.employee'].create({'name': 'Viajero Persianas', 'user_id': cls.other.id})
        cls.today = fields.Date.context_today(cls.env['safra.travel'])
        cls.pdf = base64.b64encode(b'%PDF-1.4 plan')

    def _travel(self, user=None, employee=None, **vals):
        values = {
            'employee_id': (employee or self.employee).id,
            'date_start': self.today + timedelta(days=10),
            'date_end': self.today + timedelta(days=12),
            'base_city': 'Bogotá',
            'destination_cities': 'Cali, Palmira',
            'reason': 'current_clients',
            'transport': 'air',
            'goal_met': 'yes',
            'correria_file': self.pdf,
            'correria_filename': 'plan.pdf',
            'itinerary_ids': [(0, 0, {
                'date': self.today + timedelta(days=10), 'city': 'Cali', 'client_name': 'Cliente 1',
                'client_type': 'current', 'confirmed': True})],
        }
        values.update(vals)
        return self.env['safra.travel'].with_user(user or self.traveler).create(values)

    def test_travel_defaults(self):
        travel = self._travel()
        self.assertRegex(travel.name, r'^VJ-\d{4}-\d{4}$')
        self.assertEqual((travel.days, travel.nights), (3, 2))
        self.assertEqual(travel.team_id, self.team)
        self.assertEqual(travel.manager_user_id, self.boss)

    def test_submit_requires_correria(self):
        travel = self._travel(correria_file=False)
        with self.assertRaises(UserError):
            travel.action_submit()
        travel.goal_met = 'no'
        travel.correria_file = self.pdf
        with self.assertRaises(UserError):
            travel.action_submit()

    def test_approval_flow_and_log(self):
        travel = self._travel()
        travel.action_submit()
        self.assertEqual(travel.state, 'submitted')
        self.assertEqual(travel.approval_step, 'manager')
        self.assertIn(self.boss, travel.activity_ids.user_id)
        with self.assertRaises(AccessError):
            travel.with_user(self.boss_other)._do_approve()
        travel.with_user(self.boss)._do_reject('Falta un cliente')
        self.assertEqual(travel.state, 'draft')
        travel.action_submit()
        travel.with_user(self.boss)._do_approve('Ok')
        self.assertEqual(travel.state, 'approved')
        self.assertFalse(travel.activity_ids)
        self.assertEqual(travel.approval_ids.mapped('action').count('approve'), 1)
        self.assertEqual(travel.approval_ids.filtered(lambda a: a.action == 'reject').comment, 'Falta un cliente')
        with self.assertRaises(UserError):
            travel.unlink()

    def test_visibility(self):
        travel = self._travel()
        travel_other = self._travel(user=self.other, employee=self.employee_other)
        Travel = self.env['safra.travel']
        self.assertEqual(Travel.with_user(self.traveler).search([('id', 'in', (travel | travel_other).ids)]), travel)
        self.assertEqual(Travel.with_user(self.boss).search([('id', 'in', (travel | travel_other).ids)]), travel)
        self.assertEqual(len(Travel.with_user(self.purchase).search([('id', 'in', (travel | travel_other).ids)])), 2)

    def test_late_ticket_goes_to_finance(self):
        travel = self._travel(date_start=self.today + timedelta(days=3), date_end=self.today + timedelta(days=4),
                              itinerary_ids=[(0, 0, {'date': self.today + timedelta(days=3), 'city': 'Cali'})])
        travel.action_submit()
        travel.with_user(self.boss)._do_approve()
        request = self.env['safra.travel.ticket.request'].with_user(self.traveler).create({
            'travel_id': travel.id,
            'passenger_identification': '123',
            'passenger_mobile': '300',
            'destination_city': 'Cali',
            'departure_date': self.today + timedelta(days=3),
            'departure_slot': 'morning',
            'business_line': 'telas',
        })
        self.assertEqual(request.passenger_name, 'Viajero Telas')
        self.assertEqual(request.origin_city, 'Bogotá')
        self.assertTrue(request.is_late)
        with self.assertRaises(UserError):
            request.action_submit()
        request.late_justification = 'Cita urgente con cliente'
        request.action_submit()
        request.with_user(self.boss)._do_approve()
        self.assertEqual(request.approval_step, 'finance')
        self.assertEqual(request.state, 'requested')
        with self.assertRaises(AccessError):
            request.with_user(self.boss)._do_approve()
        request.with_user(self.finance)._do_approve()
        self.assertEqual(request.state, 'approved')
        self.assertIn(self.purchase, request.activity_ids.user_id)

    def test_progress_states(self):
        travel = self._travel(date_start=self.today - timedelta(days=3), date_end=self.today - timedelta(days=1),
                              itinerary_ids=[(0, 0, {'date': self.today - timedelta(days=2), 'city': 'Cali'})])
        travel.action_submit()
        travel.with_user(self.boss)._do_approve()
        self.assertEqual(travel.state, 'to_legalize')

    def test_policy_specific_line(self):
        policy = self.env['safra.travel.policy']._get_policy(self.today)
        job = self.env['hr.job'].create({'name': 'Gerente'})
        policy.line_ids = [(0, 0, {'concept': 'hotel_night', 'city': 'Medellín', 'amount': 300000}),
                           (0, 0, {'concept': 'hotel_night', 'city': 'medellin', 'job_id': job.id, 'amount': 350000})]
        self.assertEqual(policy._get_line('hotel_night', city='MEDELLIN').amount, 300000)
        self.assertEqual(policy._get_line('hotel_night', job=job, city='Medellín').amount, 350000)
        self.assertEqual(policy._get_line('hotel_night', city='Cali').amount, 390000)
