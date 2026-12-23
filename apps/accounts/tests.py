from django.test import TestCase
from apps.accounts.models import User, AuditLog

class AccountRBACSecurityTests(TestCase):
    def test_user_roles(self):
        admin_user = User(username="admin_user", role=User.Role.ADMIN)
        consultant_user = User(username="consultant_user", role=User.Role.CONSULTANT)
        
        self.assertTrue(admin_user.can_manage_users)
        self.assertFalse(consultant_user.can_manage_users)

    def test_audit_logging(self):
        log = AuditLog.objects.create(
            action=AuditLog.Action.LOGIN,
            resource_type='Authentication',
            description="Test login event",
            ip_address="192.168.1.1"
        )
        self.assertEqual(log.action, AuditLog.Action.LOGIN)
        self.assertEqual(log.resource_type, 'Authentication')
