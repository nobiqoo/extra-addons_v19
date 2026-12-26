# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, tagged
from odoo.tools import file_open


@tagged('post_install', '-at_install')
class TestHseqManual(TransactionCase):

    def test_manual_menus_and_index(self):
        Manual = self.env['hseq.manual']
        index = Manual._manual_index()
        keys = [c['key'] for c in index['chapters']]
        self.assertIn('cap34', keys)  # Calidad ISO 9001
        self.assertIn('cap46', keys)  # Ambiental ISO 14001
        self.assertNotIn('anexo_a', keys)
        for chapter in index['chapters']:
            self.assertTrue(Manual._manual_body(chapter['file']))
        menu = self.env.ref('hseq_colombia.menu_sst_manuals_root')
        self.assertEqual(menu.parent_id, self.env.ref('hseq_colombia.menu_safety_root'))
        self.assertEqual(self.env.ref('hseq_colombia.menu_qms_manuals_root').parent_id,
                         self.env.ref('hseq_colombia.menu_qms_root'))

    def test_manual_menus_visible(self):
        # Las acciones del manual son de hseq.manual: sin ACL de lectura Odoo oculta sus menús
        user = self.env['res.users'].create({
            'name': 'Usuario SST', 'login': 'usuario_sst_manual',
            'group_ids': [(6, 0, [self.env.ref('hseq_colombia.group_safety_user').id])],
        })
        visible = self.env['ir.ui.menu'].with_user(user)._visible_menu_ids()
        for xmlid in ('menu_sst_manuals_root', 'menu_sst_manual', 'menu_sst_knowledge_home'):
            self.assertIn(self.env.ref('hseq_colombia.%s' % xmlid).id, visible)
        # Sin grupos, Odoo exige escritura sobre hseq.manual para correr la acción de servidor
        for xmlid in ('action_sst_open_manual', 'action_qms_open_manual', 'action_ems_open_manual'):
            action = self.env.ref('hseq_colombia.%s' % xmlid).with_user(user).run()
            self.assertEqual(action['type'], 'ir.actions.act_url')

    def test_manual_without_or_with_knowledge(self):
        Manual = self.env['hseq.manual']
        if not Manual._knowledge_installed():
            action = Manual.action_open_manual()
            self.assertTrue(action['url'].endswith('.pdf'))
            self.assertTrue(Manual.action_open_quality_manual()['url'].endswith('.pdf'))
            self.assertTrue(Manual.action_open_environment_manual()['url'].endswith('.pdf'))
            for url in (action['url'], Manual.action_open_quality_manual()['url'],
                        Manual.action_open_environment_manual()['url']):
                self.assertTrue(file_open(url.lstrip('/')))
            self.assertEqual(Manual.action_open_knowledge_home()['tag'], 'display_notification')
            self.assertFalse(Manual._sync_knowledge())
            return
        Article = self.env['knowledge.article']
        index = Manual._manual_index()
        old_root = Manual._sync_knowledge()
        stale = Article.create({'name': 'Capítulo viejo', 'parent_id': old_root.id})
        Manual._register_xmlid(stale, 'article_sst_manual_cap99')
        root = Manual._sync_knowledge()
        self.assertFalse(stale.active)
        children = Article.search([('parent_id', '=', root.id)])
        self.assertEqual(len(children), len(index['chapters']))
        self.assertIn('/hseq_colombia/static/manual/img/', ''.join(children.mapped('body')))
        Manual._sync_knowledge()
        self.assertEqual(Article.search_count([('parent_id', '=', root.id)]), len(index['chapters']))
        self.assertEqual(Manual.action_open_manual()['url'], '/knowledge/article/%s' % root.id)
