# -*- coding: utf-8 -*-
"""Manual de usuario dentro de Odoo.

Knowledge es de Odoo Enterprise, así que no es una dependencia del módulo: si la
base lo tiene, el manual se publica como artículos (uno raíz y uno por capítulo);
si no, los menús abren el manual en PDF incluido en el módulo.
"""
import json

from odoo import api, models, _
from odoo.exceptions import UserError
from odoo.tools import file_open

MODULE = 'hseq_colombia'
ROOT_XMLID = 'article_sst_manual_root'
PDF_URL = '/hseq_colombia/static/manual/Manual_HSEQ_Colombia_Odoo19.pdf'
QMS_PDF_URL = '/hseq_colombia/static/manual/Manual_Calidad_ISO9001_Odoo19.pdf'
EMS_PDF_URL = '/hseq_colombia/static/manual/Manual_Ambiental_ISO14001_Odoo19.pdf'
QMS_FIRST_CHAPTER = 'cap34'
EMS_FIRST_CHAPTER = 'cap46'


class HseqManual(models.AbstractModel):
    _name = 'hseq.manual'
    _description = 'Manual de usuario HSEQ'

    # ------------------------------------------------------------ utilidades
    @api.model
    def _knowledge_installed(self):
        return 'knowledge.article' in self.env

    @api.model
    def _manual_index(self):
        with file_open(f'{MODULE}/static/manual/index.json') as f:
            return json.load(f)

    @api.model
    def _manual_body(self, filename):
        with file_open(f'{MODULE}/static/manual/{filename}') as f:
            return f.read()

    @api.model
    def _ref(self, name):
        return self.env.ref(f'{MODULE}.{name}', raise_if_not_found=False)

    @api.model
    def _register_xmlid(self, record, name):
        self.env['ir.model.data'].sudo().create({
            'module': MODULE, 'name': name, 'model': record._name, 'res_id': record.id, 'noupdate': True,
        })

    # ----------------------------------------------------------- publicación
    @api.model
    def _sync_knowledge(self):
        """Crea o actualiza el artículo raíz y un artículo hijo por capítulo.

        Devuelve el artículo raíz, o False si la base no tiene Knowledge.
        """
        if not self._knowledge_installed():
            return False
        index = self._manual_index()
        Article = self.env['knowledge.article'].sudo().with_context(active_test=False)
        root = self._ref(ROOT_XMLID)
        root_vals = {
            'name': index['title'],
            'icon': index.get('icon') or '🦺',
            'body': self._manual_body(index['root_file']),
        }
        if root:
            root.sudo().write(dict(root_vals, active=True))
        else:
            # Lectura para todos los usuarios internos; Knowledge exige al menos un miembro con escritura
            admin = self.env.ref('base.partner_admin', raise_if_not_found=False) or self.env.user.partner_id
            root = Article.create(dict(root_vals, internal_permission='read', article_member_ids=[
                (0, 0, {'partner_id': admin.id, 'permission': 'write'})]))
            self._register_xmlid(root, ROOT_XMLID)
        for seq, chapter in enumerate(index['chapters'], start=1):
            xmlid = 'article_sst_manual_%s' % chapter['key']
            vals = {
                'name': chapter['title'],
                'icon': chapter.get('icon') or '📄',
                'body': self._manual_body(chapter['file']),
                'sequence': seq,
                'parent_id': root.id,
                'active': True,
            }
            article = self._ref(xmlid)
            if article:
                article.sudo().write(vals)
            else:
                article = Article.create(vals)
                self._register_xmlid(article, xmlid)
        # Capítulos de una versión anterior del manual: se archivan, no se borran.
        current = {'article_sst_manual_%s' % c['key'] for c in index['chapters']} | {ROOT_XMLID}
        stale = self.env['ir.model.data'].sudo().search([
            ('module', '=', MODULE), ('model', '=', 'knowledge.article'), ('name', '=like', 'article_sst_manual_%'),
            ('name', 'not in', list(current))])
        old = Article.browse(stale.mapped('res_id')).exists().filtered('active')
        if old:
            old.write({'active': False})
        return root

    # --------------------------------------------------------------- acciones
    @api.model
    def _open_article(self, xmlid, pdf_url):
        if not self._knowledge_installed():
            return {'type': 'ir.actions.act_url', 'url': pdf_url, 'target': 'new'}
        article = self._ref(xmlid)
        if not article or not article.active:
            self._sync_knowledge()
            article = self._ref(xmlid)
        return {'type': 'ir.actions.act_url', 'url': '/knowledge/article/%s' % article.id, 'target': 'self'}

    @api.model
    def action_open_manual(self):
        return self._open_article(ROOT_XMLID, PDF_URL)

    @api.model
    def action_open_quality_manual(self):
        return self._open_article('article_sst_manual_%s' % QMS_FIRST_CHAPTER, QMS_PDF_URL)

    @api.model
    def action_open_environment_manual(self):
        return self._open_article('article_sst_manual_%s' % EMS_FIRST_CHAPTER, EMS_PDF_URL)

    @api.model
    def action_open_knowledge_home(self):
        if not self._knowledge_installed():
            return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
                'type': 'warning', 'title': _('Knowledge no está instalado'),
                'message': _('Esta base no tiene la aplicación Knowledge (Odoo Enterprise). '
                             'El manual de HSEQ Colombia se abre en PDF.'),
            }}
        return {'type': 'ir.actions.act_url', 'url': '/knowledge/home', 'target': 'self'}

    @api.model
    def action_sync_manual(self):
        if not self._knowledge_installed():
            raise UserError(_('Esta base no tiene Knowledge: el manual se consulta en PDF desde el menú Manuales.'))
        self._sync_knowledge()
        return self.action_open_manual()
