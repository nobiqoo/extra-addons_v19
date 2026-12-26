# -*- coding: utf-8 -*-

from odoo import fields
from odoo.tests import common
from odoo.exceptions import ValidationError


class TestProjectTaskUnlink(common.TransactionCase):
    def setUp(self):
        super().setUp()
        # Create a test project
        self.project = self.env['project.project'].create({
            'name': 'Test Project',
        })
        
        # Create a test task
        self.task = self.env['project.task'].create({
            'name': 'Test Task',
            'project_id': self.project.id,
        })
        
        # Get the delete tasks group
        self.group_delete_tasks = self.env.ref('project_odone.group_delete_tasks')
        
        # Create test users - one with permission, one without
        self.user_with_permission = self.env['res.users'].create({
            'name': 'User With Delete Permission',
            'login': 'user_with_delete',
            'email': 'user_with_delete@test.com',
            # Odoo 19: sin un grupo de proyecto el usuario no tiene acceso a las tareas
            'group_ids': [(6, 0, [self.group_delete_tasks.id, self.env.ref('project.group_project_manager').id])],
        })
        
        self.user_without_permission = self.env['res.users'].create({
            'name': 'User Without Delete Permission',
            'login': 'user_without_delete',
            'email': 'user_without_delete@test.com',
        })

    def test_user_without_permission_cannot_delete_task(self):
        """Test that users without the group cannot delete tasks"""
        task = self.task.with_user(self.user_without_permission)
        with self.assertRaises(ValidationError) as cm:
            task.unlink()
        self.assertIn('¡No se pueden eliminar tareas!', str(cm.exception))

    def test_user_with_permission_can_delete_task(self):
        """Test that users with the group can delete tasks"""
        task = self.task.with_user(self.user_with_permission)
        # This should not raise an exception
        task.unlink()
        # Verify the task is deleted
        self.assertFalse(task.exists())

    def test_admin_without_group_cannot_delete_task(self):
        """Test that even admin users need the specific group to delete tasks"""
        # Create admin user without the delete group
        admin_user = self.env['res.users'].create({
            'name': 'Admin Without Delete',
            'login': 'admin_without_delete',
            'email': 'admin_without_delete@test.com',
            'group_ids': [(6, 0, [self.env.ref('base.group_system').id])],
        })
        
        task = self.task.with_user(admin_user)
        with self.assertRaises(ValidationError) as cm:
            task.unlink()
        self.assertIn('¡No se pueden eliminar tareas!', str(cm.exception))
