import datetime as dt
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.audit_logs import services as audit
from apps.audit_logs.models import AuditLog, AuditLogImmutable
from apps.core.testing import RoleTestCase

User = get_user_model()


class AuditServiceTests(TestCase):
    def test_entries_cannot_be_modified_or_deleted(self):
        entry = audit.record(AuditLog.Action.OTHER, "test", username="x", message="hello")
        entry.message = "changed"
        with self.assertRaises(AuditLogImmutable):
            entry.save()
        with self.assertRaises(AuditLogImmutable):
            entry.delete()
        with self.assertRaises(AuditLogImmutable):
            AuditLog.objects.all().delete()
        with self.assertRaises(AuditLogImmutable):
            AuditLog.objects.all().update(message="z")
        self.assertEqual(AuditLog.objects.get(pk=entry.pk).message, "hello")

    def test_changed_fields_returns_only_differences(self):
        old, new = audit.changed_fields({"a": 1, "b": 2}, {"a": 1, "b": 3, "c": 4})
        self.assertEqual(old, {"b": 2, "c": None})
        self.assertEqual(new, {"b": 3, "c": 4})

    def test_decimal_values_are_stored_as_json(self):
        entry = audit.record(AuditLog.Action.PRICE_CHANGE, "products", username="x",
                             old={"price": Decimal("1.50")}, new={"price": Decimal("2.25")})
        entry.refresh_from_db()
        self.assertEqual(entry.new_values["price"], "2.25")

    def test_username_snapshot_survives_user_deletion(self):
        user = User.objects.create_user("temp", "temp@example.com", "pass-12345-Word")
        entry = audit.record(AuditLog.Action.OTHER, "test", user=user)
        user.delete()
        entry.refresh_from_db()
        self.assertIsNone(entry.user)
        self.assertEqual(entry.username, "temp")

    def test_snapshot_converts_related_models_to_text(self):
        user = User.objects.create_user("snap", "snap@example.com", "pass-12345-Word")
        self.assertEqual(audit.snapshot(user, ["username", "email"]), {"username": "snap", "email": "snap@example.com"})


class AuditViewTests(RoleTestCase):
    def setUp(self):
        audit.record(AuditLog.Action.CREATE, "products", user=self.owner, message="Product A created",
                     new={"name": "A"})
        audit.record(AuditLog.Action.UPDATE, "inventory", user=self.owner, message="Stock changed",
                     old={"qty": 1}, new={"qty": 5})

    def test_list_requires_permission(self):
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(reverse("audit_logs:list")).status_code, 403)

    def test_list_filters(self):
        self.client.force_login(self.owner)
        resp = self.client.get(reverse("audit_logs:list"), {"module": "products"})
        self.assertEqual([e.message for e in resp.context["page_obj"]], ["Product A created"])
        resp = self.client.get(reverse("audit_logs:list"), {"action": "update", "module": "inventory"})
        self.assertEqual(len(resp.context["page_obj"]), 1)
        resp = self.client.get(reverse("audit_logs:list"), {"q": "stock"})
        self.assertEqual(len(resp.context["page_obj"]), 1)

    def test_date_filter_uses_local_day_boundaries(self):
        self.client.force_login(self.owner)
        tomorrow = (timezone.localdate() + dt.timedelta(days=1)).isoformat()
        self.assertEqual(len(self.client.get(reverse("audit_logs:list"), {"from": tomorrow}).context["page_obj"]), 0)
        today = timezone.localdate().isoformat()
        resp = self.client.get(reverse("audit_logs:list"), {"from": today, "to": today, "module": "products"})
        self.assertEqual(len(resp.context["page_obj"]), 1)

    def test_detail_shows_before_and_after(self):
        entry = AuditLog.objects.get(module="inventory")
        self.client.force_login(self.owner)
        resp = self.client.get(reverse("audit_logs:detail", args=[entry.pk]))
        self.assertEqual(resp.context["rows"], [{"field": "qty", "old": 1, "new": 5}])

    def test_no_edit_or_delete_endpoints_exist(self):
        entry = AuditLog.objects.first()
        self.client.force_login(self.superuser)
        self.assertEqual(self.client.post(reverse("audit_logs:detail", args=[entry.pk])).status_code in (200, 405), True)
        self.assertEqual(AuditLog.objects.filter(pk=entry.pk).count(), 1)
