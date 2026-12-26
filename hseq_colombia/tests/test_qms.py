# -*- coding: utf-8 -*-
import base64
import io
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, TransactionCase, new_test_user, tagged

from odoo.addons.hseq_colombia.controllers.qms import stamp_uncontrolled_copy
from .common import create_employee


def _pdf_bytes():
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    can = canvas.Canvas(buf)
    can.drawString(100, 750, 'Procedimiento de compras')
    can.showPage()
    can.save()
    return buf.getvalue()


@tagged('post_install', '-at_install')
class TestQms(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.manager = new_test_user(cls.env, 'qms_manager', groups='hseq_colombia.group_qms_manager',
                                    name='Responsable Calidad')
        cls.auditor = new_test_user(cls.env, 'qms_auditor', groups='hseq_colombia.group_qms_auditor',
                                    name='Líder de proceso')
        cls.reader = new_test_user(cls.env, 'qms_reader', groups='hseq_colombia.group_qms_user',
                                   name='Consulta calidad')
        cls.leader = create_employee(cls.env, {'name': 'Líder Compras'})
        cls.auditor_emp = create_employee(cls.env, {'name': 'Auditora interna'})
        cls.process = cls.env['qms.process'].create({
            'name': 'Compras', 'code': 'AP-01', 'process_type': 'support', 'leader_id': cls.leader.id})
        cls.product = cls.env['product.product'].create({'name': 'Tubo de cobre', 'is_storable': True})
        cls.supplier = cls.env['res.partner'].create({'name': 'Proveedor crítico', 'qms_critical_supplier': True})
        cls.customer = cls.env['res.partner'].create({'name': 'Cliente', 'email': 'cliente@example.com'})

    # ------------------------------------------------------------ contexto
    def test_context_generates_risks_and_opportunities(self):
        analysis = self.env['qms.context.analysis'].create({
            'name': 'Contexto 2027', 'analysis_type': 'dofa',
            'line_ids': [(0, 0, {'category': 'weakness', 'name': 'Dependencia de un proveedor', 'impact': '3',
                                 'process_id': self.process.id}),
                         (0, 0, {'category': 'opportunity', 'name': 'Nuevo mercado'})],
        })
        self.assertEqual(analysis.pending_lines, 2)
        analysis.action_generate_risks()
        risks = analysis.risk_ids
        self.assertEqual(sorted(risks.mapped('record_type')), ['opportunity', 'risk'])
        self.assertEqual(set(risks.mapped('management_system')), {'quality'})
        self.assertEqual(analysis.pending_lines, 0)
        self.assertEqual(self.process.risk_count, 1)
        analysis.action_approve()
        self.assertEqual(analysis.state, 'approved')
        self.assertEqual(analysis.next_review_date, analysis.date + relativedelta(years=1))

    def test_risk_approval_creates_plan_action(self):
        Risk = self.env['risk.assessment'].with_context(default_management_system='quality')
        high = Risk.create({'title': 'Retraso en importaciones', 'likelihood': '4', 'impact': '4',
                            'process_id': self.process.id, 'treatment': 'mitigate'})
        low = Risk.create({'title': 'Riesgo menor', 'likelihood': '1', 'impact': '2', 'treatment': 'mitigate'})
        opp = Risk.create({'title': 'Certificar proveedores', 'record_type': 'opportunity', 'likelihood': '3',
                           'impact': '3', 'treatment': 'exploit'})
        (high | low | opp).action_submit_review()
        (high | low | opp).action_approve()
        self.assertEqual(len(high.action_ids), 1)
        self.assertEqual(high.action_ids.management_system, 'quality')
        self.assertEqual(high.action_ids.process_id, self.process)
        self.assertFalse(low.action_ids)
        self.assertEqual(opp.action_ids.action_type, 'improvement')
        # Un riesgo de SST sigue exigiendo peligros
        sst = self.env['risk.assessment'].create({'title': 'Trabajo en alturas'})
        self.assertEqual(sst.management_system, 'sst')
        with self.assertRaises(UserError):
            sst.action_submit_review()

    # ---------------------------------------------------------- documentos
    def test_document_lifecycle_and_uncontrolled_copy(self):
        Doc = self.env['qms.document']
        doc = Doc.create({'name': 'Procedimiento de compras', 'code': 'AP-01-P01', 'process_id': self.process.id,
                          'approver_id': self.manager.id})
        with self.assertRaises(UserError):
            doc.action_submit_review()  # sin archivo
        doc.write({'attachment': base64.b64encode(_pdf_bytes()), 'attachment_name': 'compras.pdf'})
        doc.action_submit_review()
        with self.assertRaises(UserError):
            doc.with_user(self.auditor).action_approve()  # no es quien aprueba
        doc.with_user(self.manager).action_approve()
        self.assertEqual(doc.state, 'approved')
        self.assertEqual(len(doc.revision_ids), 1)
        self.assertEqual(doc.next_review_date, fields.Date.today() + relativedelta(months=12))
        # Nueva versión: exige describir el cambio y deja obsoleta la anterior al aprobarse
        v2 = Doc.browse(doc.action_new_version()['res_id'])
        self.assertEqual(v2.version, 2)
        with self.assertRaises(UserError):
            v2.action_submit_review()
        v2.change_description = 'Se agrega la evaluación de proveedores'
        v2.action_submit_review()
        v2.with_user(self.manager).action_approve()
        self.assertEqual(doc.state, 'obsolete')
        self.assertEqual(self.process.document_count, 1)
        # La consulta solo ve documentos vigentes
        draft = Doc.create({'name': 'Borrador', 'code': 'X-01'})
        visible = Doc.with_user(self.reader).search([('id', 'in', (doc | v2 | draft).ids)])
        self.assertEqual(visible, v2)
        # Sello de copia no controlada
        stamped = stamp_uncontrolled_copy(_pdf_bytes(), 'COPIA NO CONTROLADA – prueba')
        self.assertTrue(stamped.startswith(b'%PDF'))
        self.assertGreater(len(stamped), 500)
        self.assertEqual(v2.action_download()['url'], '/hseq/qms/document/%s/download' % v2.id)

    def test_document_review_cron(self):
        doc = self.env['qms.document'].create({'name': 'Manual', 'code': 'M-01', 'url': 'https://example.com',
                                               'approver_id': self.env.user.id, 'process_id': self.process.id})
        doc.action_submit_review()
        doc.action_approve()
        doc.next_review_date = fields.Date.today() + timedelta(days=5)
        self.env['qms.document']._cron_review_due()
        self.assertTrue(doc.activity_ids.filtered(lambda a: 'M-01' in (a.summary or '')))

    # ---------------------------------------------------------- metrología
    def test_metrology_blocks_and_impact(self):
        Equipment = self.env['qms.metrology.equipment']
        eq = Equipment.create({'name': 'Calibrador pie de rey', 'code': 'MET-01', 'emp': 0.02,
                               'frequency_months': 12})
        self.env['qms.metrology.calibration'].create({'equipment_id': eq.id, 'measured_error': 0.01,
                                                      'date': fields.Date.today() - relativedelta(months=2)})
        self.assertEqual(eq.state, 'active')
        release = self.env['qms.product.release'].create({'product_id': self.product.id, 'equipment_ids': [(4, eq.id)],
                                                          'result': 'conform'})
        release.action_done()
        # Calibración fuera de tolerancia: bloquea y pide evaluar impacto
        self.env['qms.metrology.calibration'].create({'equipment_id': eq.id, 'measured_error': 0.05})
        self.assertEqual(eq.state, 'out_of_tolerance')
        self.assertTrue(eq.impact_required)
        self.assertIn(release, eq.release_ids)
        with self.assertRaises(ValidationError):
            self.env['qms.product.release'].create({'product_id': self.product.id, 'equipment_ids': [(4, eq.id)]})
        with self.assertRaises(UserError):
            eq.action_reactivate()
        eq.impact_assessment = '<p>Se reinspeccionaron los lotes liberados.</p>'
        eq.action_close_impact()
        self.env['qms.metrology.calibration'].create({'equipment_id': eq.id, 'measured_error': 0.0})
        eq.action_reactivate()
        self.assertEqual(eq.state, 'active')
        # Cron: vencida
        eq.calibration_ids.write({'next_date': fields.Date.today() - timedelta(days=1)})
        Equipment._cron_calibration()
        self.assertEqual(eq.state, 'expired')

    # ------------------------------------------------------------- PNC
    def test_pnc_flow(self):
        PNC = self.env['qms.non.conforming']
        pnc = PNC.create({'product_id': self.product.id, 'severity': 'critical', 'quantity': 5,
                          'description': '<p>Diámetro fuera de especificación</p>', 'process_id': self.process.id})
        self.assertTrue(pnc.name.startswith('PNC/'))
        pnc.action_evaluate()
        pnc.disposition = 'concession'
        with self.assertRaises(UserError):
            pnc.action_set_disposition()
        pnc.write({'concession_partner_id': self.customer.id, 'concession_date': fields.Date.today()})
        pnc.action_set_disposition()
        with self.assertRaises(UserError):
            pnc.action_close()  # crítico sin acción correctiva
        pnc.action_create_action()
        self.assertEqual(pnc.action_id.pnc_id, pnc)
        self.assertEqual(pnc.action_id.management_system, 'quality')
        pnc.action_close()
        self.assertEqual(pnc.state, 'closed')
        # Recurrencia: 3 PNC del mismo producto en la ventana
        PNC.create({'product_id': self.product.id, 'description': '<p>x</p>'})
        third = PNC.create({'product_id': self.product.id, 'description': '<p>y</p>'})
        self.assertTrue(third.recurrent)
        # Liberación no conforme crea PNC
        release = self.env['qms.product.release'].create({'product_id': self.product.id, 'result': 'nonconform',
                                                          'results': 'Rayado'})
        release.action_done()
        self.assertTrue(release.nonconforming_id)
        self.assertEqual(release.nonconforming_id.release_id, release)

    # ------------------------------------------------------------ PQRS
    def test_complaint_flow(self):
        Complaint = self.env['qms.customer.complaint']
        claim = Complaint.create({'complaint_type': 'claim', 'partner_id': self.customer.id,
                                  'subject': 'Producto defectuoso', 'responsible_id': self.auditor.id,
                                  'process_id': self.process.id})
        self.assertEqual(claim.sla_days, 15)
        self.assertTrue(claim.sla_deadline > claim.received_date + timedelta(days=15))
        with self.assertRaises(UserError):
            claim.action_answer()
        claim.write({'response': '<p>Reponemos el producto.</p>', 'justified': 'yes'})
        claim.action_answer()
        with self.assertRaises(UserError):
            claim.action_close()  # reclamo procedente sin acción
        claim.action_create_action()
        self.assertEqual(claim.action_id.complaint_id, claim)
        claim.action_close()
        self.assertEqual(claim.state, 'closed')
        self.assertEqual(self.process.complaint_count, 1)
        # Alerta a 48 horas
        late = Complaint.create({'complaint_type': 'complaint', 'partner_id': self.customer.id, 'subject': 'Demora',
                                 'responsible_id': self.auditor.id})
        late.sla_deadline = fields.Datetime.now() + timedelta(hours=10)
        Complaint._cron_sla_warning()
        self.assertTrue(late.activity_ids.filtered(lambda a: a.summary == 'PQRS por vencer'))
        suggestion = Complaint.create({'complaint_type': 'suggestion', 'partner_id': self.customer.id,
                                       'subject': 'Idea'})
        self.assertEqual(suggestion.sla_days, 30)

    def test_satisfaction_measurement(self):
        survey = self.env['survey.survey'].create({'title': 'Satisfacción', 'scoring_type': 'scoring_with_answers'})
        measure = self.env['qms.satisfaction.measurement'].create({
            'name': 'T1', 'survey_id': survey.id, 'date_from': fields.Date.today() - timedelta(days=30),
            'date_to': fields.Date.today()})
        measure.action_compute()
        self.assertEqual(measure.response_count, 0)
        self.assertFalse(measure.achieved)

    # ------------------------------------------------------- proveedores
    def test_supplier_evaluation_and_purchase_warning(self):
        evaluation = self.env['qms.supplier.evaluation'].create({'partner_id': self.supplier.id,
                                                                 'evaluation_type': 'selection',
                                                                 'process_id': self.process.id})
        self.assertEqual(len(evaluation.line_ids), 4)
        evaluation.action_compute_suggested()
        for line in evaluation.line_ids:
            line.score = 50
        self.assertEqual(evaluation.status, 'rejected')
        evaluation.action_done()
        self.assertEqual(self.supplier.qms_supplier_status, 'rejected')
        self.assertTrue(evaluation.action_id)
        self.assertEqual(evaluation.action_id.process_id, self.process)
        self.assertEqual(self.process.supplier_evaluation_count, 1)
        self.assertEqual(self.supplier.qms_next_evaluation_date, evaluation.date + relativedelta(months=12))
        order = self.env['purchase.order'].create({
            'partner_id': self.supplier.id,
            'order_line': [(0, 0, {'product_id': self.product.id, 'product_qty': 1, 'price_unit': 10})]})
        self.assertIn('NO APROBADO', order.qms_supplier_warning)
        self.company.qms_block_rejected_suppliers = True
        buyer = self._purchase_user()
        with self.assertRaises(UserError):
            order.with_user(buyer).button_confirm()
        order.button_confirm()  # el administrador es responsable de calidad
        self.assertEqual(order.state, 'purchase')
        # Reevaluación
        self.supplier.qms_next_evaluation_date = fields.Date.today() - timedelta(days=1)
        self.env['qms.supplier.evaluation']._cron_reevaluation()
        self.assertTrue(self.supplier.activity_ids.filtered(lambda a: a.summary == 'Reevaluar proveedor'))

    def _purchase_user(self):
        return new_test_user(self.env, 'buyer', groups='purchase.group_purchase_user', name='Comprador')

    # ------------------------------------------------ autoevaluación ISO
    def test_iso_assessment(self):
        clauses = self.env['qms.iso9001.clause'].search([('standard', '=', 'iso9001')])
        self.assertGreaterEqual(len(clauses), 45)
        self.assertEqual(clauses[0].code, '4.1')
        self.assertEqual(clauses[-1].code, '10.3')
        assessment = self.env['qms.iso9001.assessment'].create({})
        self.assertEqual(len(assessment.line_ids), len(clauses))
        self.assertEqual(len(assessment.chapter_ids), 7)
        chapter4 = assessment.line_ids.filtered(lambda l: l.chapter == '4')
        chapter4[0].compliance_level = 'compliant'
        chapter4[1].compliance_level = 'partial'
        chapter4[2].compliance_level = 'non_compliant'
        chapter4[3].compliance_level = 'na'
        self.assertAlmostEqual(assessment.score, 50.0)
        result4 = assessment.chapter_ids.filtered(lambda c: c.chapter == '4')
        self.assertAlmostEqual(result4.score, 50.0)
        self.assertEqual(result4.gap_count, 2)
        assessment.action_generate_gap_plan()
        self.assertEqual(len(assessment.action_ids), 2)
        with self.assertRaises(UserError):
            assessment.action_done()  # quedan numerales sin calificar

    # ----------------------------------------------- auditoría y revisión
    def test_quality_audit(self):
        audit = self.env['hse.audit'].create({'management_system': 'quality', 'audit_type': 'internal'})
        self.assertTrue(audit.line_ids)
        self.assertEqual(set(audit.line_ids.criterion_id.mapped('management_system')), {'quality'})
        with self.assertRaises(UserError):
            audit.action_start()  # sin procesos
        audit.write({'process_ids': [(4, self.process.id)], 'auditor_competence': 'Auditor ISO 9001',
                     'auditor_employee_id': self.leader.id})
        with self.assertRaises(UserError):
            audit.action_start()  # el líder no audita su propio proceso
        audit.auditor_employee_id = self.auditor_emp
        audit.action_start()  # no exige COPASST
        self.assertEqual(audit.state, 'in_progress')
        # Acciones de una auditoría con varios procesos
        other = self.env['qms.process'].create({'name': 'Ventas', 'code': 'MI-01'})
        audit.write({'process_ids': [(4, other.id)],
                     'finding_ids': [(0, 0, {'finding_type': 'nc_minor', 'name': 'Sin registro', 'process_id': other.id})]})
        audit.action_generate_actions()
        self.assertEqual(audit.action_ids.management_system, 'quality')
        sst_audit = self.env['hse.audit'].create({})
        self.assertEqual(set(sst_audit.line_ids.criterion_id.mapped('management_system')), {'sst'})
        integrated = self.env['hse.audit'].create({'management_system': 'integrated'})
        env_count = self.env['hse.audit.criterion'].search_count([('management_system', '=', 'environment')])
        self.assertEqual(len(integrated.line_ids), len(sst_audit.line_ids) + len(audit.line_ids) + env_count)

    def test_quality_management_review(self):
        review = self.env['hse.management.review'].create({'management_system': 'quality',
                                                           'chaired_by': 'Gerente general'})
        inputs = review.line_ids.filtered(lambda l: l.topic_kind == 'input')
        outputs = review.line_ids.filtered(lambda l: l.topic_kind == 'output')
        self.assertEqual(len(inputs), 12)
        self.assertEqual(len(outputs), 3)
        self.assertIn('SGC', review.name)
        with self.assertRaises(UserError):
            review.action_done()
        review.line_ids.write({'conclusion': 'Analizado'})
        review.conclusions = '<p>El SGC es conveniente, adecuado y eficaz.</p>'
        review.action_done()
        self.assertEqual(review.state, 'done')
        sst_review = self.env['hse.management.review'].create({'chaired_by': 'Gerente', 'year': 2020})
        self.assertEqual(set(sst_review.line_ids.mapped('management_system')), {'sst'})

    def test_quality_change(self):
        change = self.env['hse.change.request'].create({
            'management_system': 'quality', 'title': 'Nuevo proveedor de cobre', 'category': 'process',
            'planned_date': fields.Date.today()})
        self.assertTrue(change.checklist_ids)
        self.assertEqual(set(change.checklist_ids.template_id.mapped('management_system')), {'quality'})
        change.action_assess()
        with self.assertRaises(UserError):
            change.action_approve()
        change.write({'qms_purpose': 'Reducir costos', 'affected_process_ids': [(4, self.process.id)],
                      'impact_level': 'medium'})
        change.action_approve()
        self.assertEqual(change.state, 'approved')

    # ------------------------------------------------------- ventas
    def test_sale_requirements_review(self):
        self.company.qms_require_sale_review = True
        order = self.env['sale.order'].create({
            'partner_id': self.customer.id,
            'order_line': [(0, 0, {'product_id': self.product.id, 'product_uom_qty': 1})]})
        with self.assertRaises(UserError):
            order.action_confirm()
        order.action_qms_review_requirements()
        order.action_confirm()
        self.assertEqual(order.state, 'sale')

    # ------------------------------------------------- permisos y vistas
    def test_quality_user_access_and_forms(self):
        sst_action = self.env['safety.action'].create({'name': 'Acción SST'})
        qms_action = self.env['safety.action'].create({'name': 'Acción calidad', 'management_system': 'quality'})
        visible = self.env['safety.action'].with_user(self.auditor).search([('id', 'in', (sst_action | qms_action).ids)])
        self.assertEqual(visible, qms_action)
        with self.assertRaises(AccessError):
            self.env['qms.process'].with_user(self.reader).create({'name': 'X'})
        # Los formularios de calidad abren con un usuario que no es de SST
        env = self.env(user=self.auditor)
        views = {
            'hse.audit': 'hseq_colombia.view_qms_audit_form',
            'hse.management.review': 'hseq_colombia.view_qms_review_form',
            'risk.assessment': 'hseq_colombia.view_qms_risk_form',
            'hse.change.request': 'hseq_colombia.view_qms_change_form',
        }
        for model, view in views.items():
            with Form(env[model].with_context(default_management_system='quality'), view=view) as form:
                if model == 'risk.assessment':
                    form.title = 'Riesgo'
                elif model == 'hse.management.review':
                    form.chaired_by = 'Gerente'
                elif model == 'hse.change.request':
                    form.title = 'Cambio'
                    form.category = 'process'
                    form.planned_date = fields.Date.today()
        for model in ('qms.process', 'qms.non.conforming', 'qms.customer.complaint', 'qms.document',
                      'qms.metrology.equipment', 'qms.supplier.evaluation', 'qms.iso9001.assessment',
                      'qms.context.analysis', 'qms.product.release', 'qms.design.project', 'qms.customer.property'):
            env[model].get_views([(False, 'form'), (False, 'list')])
        with Form(env['qms.non.conforming']) as form:
            form.product_id = self.product
            form.description = '<p>Defecto</p>'
        with Form(self.env(user=self.reader)['qms.customer.complaint']) as form:
            form.partner_id = self.customer
            form.subject = 'Consulta'

    def test_dashboard_boards_by_system(self):
        Board = self.env['safety.dashboard.board']
        quality = Board.with_context(hseq_management_system='quality').get_boards()
        self.assertIn(self.env.ref('hseq_colombia.board_qms').id, [b['id'] for b in quality])
        sst = Board.with_context(hseq_management_system='sst').get_boards()
        self.assertNotIn(self.env.ref('hseq_colombia.board_qms').id, [b['id'] for b in sst])
        data = self.env.ref('hseq_colombia.board_qms').with_user(self.auditor).get_board_data()
        self.assertEqual(len(data), len(self.env.ref('hseq_colombia.board_qms').chart_ids))
