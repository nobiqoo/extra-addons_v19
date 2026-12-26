# -*- coding: utf-8 -*-
from . import models
from odoo import api, SUPERUSER_ID


def post_init_hook(env):
    """Al instalar, solo el administrador accede al módulo.

    Los demás usuarios no ven el menú hasta que se les asigne el grupo de
    usuario o administrador de almacenamiento. Solo corre en instalaciones
    nuevas: no modifica los permisos de bases donde ya estaba instalado.
    """
    manager = env.ref('storage_analyzer.group_storage_analyzer_manager')
    admins = env.ref('base.user_admin') | env.ref('base.user_root')
    admins.write({'group_ids': [(4, manager.id)]})
