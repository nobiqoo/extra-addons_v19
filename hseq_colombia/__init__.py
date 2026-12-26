# -*- coding: utf-8 -*-
from . import models
from . import controllers


def post_init_hook(env):
    """Publica el manual en Knowledge cuando la base lo tiene instalado."""
    env['hseq.manual']._sync_knowledge()
