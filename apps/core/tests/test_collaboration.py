from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import BusinessEntityMembership, BusinessEntityStaffMembership, User
from apps.core.collaboration import KEY, location
from apps.core.models import BusinessSubscription, ChatPost, Conversation, InternalMail, MailDelivery, SubscriptionPlan
from apps.core.registry import synchronize


class CommunicationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        synchronize(dry_run=False)

        def user(name):
            return User.objects.create_user(name, f"{name}@example.test")

        cls.owner, cls.staff, cls.admin, cls.foreign = map(user, ("alex", "person", "delegate", "outside"))
        cls.platform = User.objects.create_superuser("platform", "platform@example.test", "test")
        cls.a = create_business_entity(owner=cls.owner, code="A", registered_name="Alpha")
        cls.b = create_business_entity(owner=cls.foreign, code="B", registered_name="Bravo")
        cls.member = BusinessEntityStaffMembership.objects.create(
            business_entity=cls.a, user=cls.staff, created_by=cls.owner, employee_id="STAFF")
        BusinessEntityMembership.objects.create(business_entity=cls.a, user=cls.admin, role="administrator")
        plan = SubscriptionPlan.objects.create(code="collab", version=1)
        plan.modules.add(KEY)
        cls.sub = BusinessSubscription.objects.create(business=cls.a, plan=plan, starts_at=timezone.now())

    def setUp(self):
        self.client.force_login(self.owner)
        self.data = dict(recipients=[self.staff.pk, self.admin.pk], style="letter", subject="Planning",
                         body="<script>bad()</script>", action="send")

    def test_folders_and_private_delivery(self):
        url = location(self.a, "compose")
        self.assertNotContains(self.client.get(url), "@outside")
        self.client.post(url, dict(self.data, action="drafts"))
        mail = InternalMail.objects.get()
        url = location(self.a, "compose", mail.pk)
        self.assertRedirects(self.client.post(url, dict(self.data, action="outbox")), location(self.a, "outbox"))
        self.assertFalse(MailDelivery.objects.exists())
        self.assertRedirects(self.client.post(url, self.data), location(self.a, "sent"))
        self.assertEqual(self.client.post(url, self.data).status_code, 404)
        self.assertEqual(MailDelivery.objects.count(), 2)
        delivery = MailDelivery.objects.get(recipient=self.staff)
        reader = location(self.a, "inbox", delivery.pk)
        self.assertEqual(self.client.get(reader).status_code, 404)
        self.client.force_login(self.staff)
        self.assertContains(self.client.post(reader), "&lt;script&gt;")
        self.assertEqual(MailDelivery.objects.filter(read_at=None).count(), 1)
        self.client.post(reader, {"action": "unread"})
        self.assertEqual(MailDelivery.objects.filter(read_at=None).count(), 2)
        self.assertEqual(self.client.get(location(self.a, "sent", mail.pk)).status_code, 404)

    def test_no_cross_business_or_expired_access(self):
        self.client.post(location(self.a, "compose"), dict(self.data, recipients=[self.foreign.pk]))
        self.assertFalse(InternalMail.objects.exists())
        self.assertEqual(self.client.get(location(self.b, "inbox")).status_code, 404)
        self.assertEqual(self.client.get(location(None, "compose")).status_code, 403)
        self.sub.suspended_modules.add(KEY)
        self.assertEqual(self.client.post(location(self.a, "compose"), self.data).status_code, 403)
        self.assertEqual(self.client.get(location(self.a, "chat")).status_code, 403)

    def test_announcements(self):
        self.client.force_login(self.platform)
        url = location(None, "compose")
        self.assertEqual(self.client.get(location(self.a, "inbox")).status_code, 403)
        for audience, count in (("owners", 2), ("admins", 1), ("leaders", 3), ("everyone", 4)):
            data = dict(self.data, audience=audience)
            self.assertEqual(self.client.post(url, data).status_code, 200)
            self.assertFalse(InternalMail.objects.filter(audience=audience).exists())
            self.assertRedirects(self.client.post(url, dict(data, confirm="yes")), location(None, "sent"))
            self.assertEqual(MailDelivery.objects.filter(mail__audience=audience).count(), count)
        self.client.force_login(self.foreign)
        self.assertContains(self.client.get(location(self.b, "inbox")), "Planning")
        self.assertEqual(self.client.get(location(self.b, "compose")).status_code, 403)

    def test_direct_group_and_revocation(self):
        create = location(self.a, "new-chat")
        self.client.post(create, {"recipients": [self.foreign.pk]})
        self.assertFalse(Conversation.objects.exists())
        for _ in range(2):
            self.client.post(create, {"recipients": [self.staff.pk]})
        room = Conversation.objects.get()
        url = location(self.a, "chat", room.pk)
        self.assertRedirects(self.client.post(url, {"action": "post", "body": "Private"}), url)
        self.client.post(create, {"recipients": [self.staff.pk, self.admin.pk], "title": "Group"})
        self.assertEqual(Conversation.objects.get(title="Group").members.count(), 3)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.staff)
        self.assertContains(self.client.get(location(self.a, "chat")), "Group")
        self.assertContains(self.client.post(url, {"action": "seen"}), "Private")
        self.member.is_active = False
        self.member.save()
        self.assertEqual(self.client.post(url, {"action": "seen"}).status_code, 404)
        self.assertEqual(self.client.post(url, {"action": "post", "body": "Blocked"}).status_code, 404)
        self.assertEqual(ChatPost.objects.count(), 1)


    def test_workspace_shortcuts_are_scoped_and_do_not_mark_read(self):
        from apps.core.collaboration import communication_shortcuts

        self.client.post(location(self.a, "compose"), self.data)
        self.client.post(location(self.a, "new-chat"), {"recipients": [self.staff.pk]})
        room = Conversation.objects.get()
        ChatPost.objects.create(room=room, author=self.owner, body="Confidential")
        self.client.force_login(self.staff)
        response = self.client.get(location(self.a, "inbox"))
        self.assertContains(response, 'aria-label="Mail (1 unread)"')
        self.assertContains(response, 'aria-label="Chat (1 unread conversation)"')
        self.assertNotContains(response, "Confidential")
        self.assertIsNone(MailDelivery.objects.get(recipient=self.staff).read_at)
        self.assertEqual(room.participants.get(user=self.staff).last_seen, 0)
        self.assertEqual(communication_shortcuts(self.staff, None, self.b.pk), {})
        self.assertEqual(communication_shortcuts(self.platform, None, self.a.pk), {})
        self.assertEqual(communication_shortcuts(self.admin, None)["chat_count"], 0)
        self.sub.suspended_modules.add(KEY)
        shortcuts = communication_shortcuts(self.staff, None)
        self.assertEqual(shortcuts["mail_count"], 0)
        self.assertNotIn("rooms", shortcuts)
        self.member.is_active = False
        self.member.save()
        self.assertEqual(communication_shortcuts(self.staff, None), {})
