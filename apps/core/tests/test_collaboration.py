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

    def test_mail_search_requires_a_query_and_current_membership(self):
        search = location(self.a, "people")
        self.assertNotContains(self.client.get(location(self.a, "compose")), "@person")
        self.assertEqual(self.client.get(search, {"q": "p"}).json()["results"], [])
        hits = self.client.get(search, {"q": "per"}).json()["results"]
        self.assertEqual([hit["id"] for hit in hits], [str(self.staff.pk)])
        self.assertEqual(self.client.get(search, {"q": "outside"}).json()["results"], [])
        self.assertEqual(self.client.get(location(self.b, "people"), {"q": "out"}).status_code, 404)
        self.sub.suspended_modules.add(KEY)
        self.assertEqual(self.client.get(search, {"q": "per"}).status_code, 403)

    def test_rich_mail_blind_copy_and_markup(self):
        url = location(self.a, "compose")
        html = ('<strong>Schedule</strong><script>alert(1)</script><img src="bad">'
                '<a href="javascript:alert(1)">Unsafe</a><a href="https://example.com">Visit</a>')
        data = dict(self.data, recipients=[self.staff.pk], bcc=[self.admin.pk], rich_body=html)
        self.assertContains(self.client.post(url, dict(data, cc=[self.staff.pk])), "only once")
        self.client.post(url, dict(data, bcc=[self.foreign.pk]))
        self.assertFalse(InternalMail.objects.exists())
        self.assertRedirects(self.client.post(url, data), location(self.a, "sent"))
        self.assertEqual(MailDelivery.objects.count(), 2)
        mail = InternalMail.objects.get()
        self.assertNotIn("javascript:", mail.rich_body)
        self.assertNotIn("<script", mail.rich_body)
        self.assertNotIn("<img", mail.rich_body)
        self.assertIn('href="https://example.com"', mail.rich_body)
        self.client.force_login(self.staff)
        delivery = MailDelivery.objects.get(recipient=self.staff)
        response = self.client.get(location(self.a, "inbox", delivery.pk))
        self.assertContains(response, "<strong>Schedule</strong>")
        self.assertNotContains(response, "Bcc ·")

    def test_private_attachment_draft_queue_and_delivery(self):
        from tempfile import TemporaryDirectory
        from django.core.files.uploadedfile import SimpleUploadedFile

        url = location(self.a, "compose")
        data = dict(self.data, recipients=[self.staff.pk], action="drafts")
        with TemporaryDirectory() as root, self.settings(PRIVATE_MAIL_ROOT=root):
            invalid = SimpleUploadedFile("test.jpg", b"not a jpeg")
            self.assertContains(self.client.post(url, dict(data, attachments=invalid)), "Invalid or unsupported")
            self.assertFalse(InternalMail.objects.exists())
            file = SimpleUploadedFile("notes.txt", b"Private notes")
            self.assertRedirects(self.client.post(url, dict(data, attachments=file)), location(self.a, "drafts"))
            mail = InternalMail.objects.get()
            download = location(self.a, "attachment", mail.attachments.get().pk)
            edit = location(self.a, "compose", mail.pk)
            self.assertContains(self.client.get(edit), "notes.txt")
            self.assertContains(self.client.get(edit), "@person")
            self.client.force_login(self.staff)
            self.assertEqual(self.client.get(download).status_code, 404)
            self.client.force_login(self.owner)
            self.assertRedirects(self.client.post(edit, dict(data, action="outbox")), location(self.a, "outbox"))
            self.assertRedirects(self.client.post(edit, dict(data, action="send")), location(self.a, "sent"))
            self.client.force_login(self.admin)
            self.assertEqual(self.client.get(download).status_code, 404)
            self.client.force_login(self.staff)
            result = self.client.get(download)
            self.assertIn("attachment", result["Content-Disposition"])
            self.assertEqual(b"".join(result.streaming_content), b"Private notes")
            self.sub.suspended_modules.add(KEY)
            self.assertEqual(self.client.get(download).status_code, 404)

    def test_reply_from_inbox_and_sent_never_copies_blind_recipients(self):
        self.client.post(location(self.a, "compose"), dict(
            self.data, recipients=[self.staff.pk], bcc=[self.admin.pk],
            rich_body="<b>Agenda</b><script>unsafe()</script>",
        ))
        source = InternalMail.objects.get()
        reply = location(self.a, "reply", source.pk)
        forward = location(self.a, "forward", source.pk)
        delivery = source.deliveries.get(recipient=self.staff)
        for actor, reader, target in (
            (self.owner, location(self.a, "sent", source.pk), self.staff),
            (self.staff, location(self.a, "inbox", delivery.pk), self.owner),
        ):
            self.client.force_login(actor)
            detail = self.client.get(reader)
            self.assertContains(detail, reply)
            self.assertContains(detail, forward)
            response = self.client.get(reply)
            self.assertContains(response, "Re: Planning")
            self.assertContains(response, "<b>Agenda</b>")
            self.assertNotContains(response, "unsafe()")
            self.assertContains(response, f"@{target.username}")
            self.assertNotContains(response, "@delegate")
            self.assertNotContains(self.client.get(forward), 'name="recipients"')
        self.assertEqual(InternalMail.objects.count(), 1)
        self.assertRedirects(self.client.post(reply, dict(
            self.data, recipients=[self.owner.pk], subject="Re: Planning", body="Confirmed",
        )), location(self.a, "sent"))
        sent = InternalMail.objects.exclude(pk=source.pk).get()
        self.assertEqual(sent.deliveries.get().recipient, self.owner)
        self.assertFalse(sent.bcc.exists())
        source.refresh_from_db()
        self.assertEqual(source.subject, "Planning")

    def test_forward_copies_only_selected_files_into_private_draft(self):
        from tempfile import TemporaryDirectory
        from django.core.files.uploadedfile import SimpleUploadedFile

        with TemporaryDirectory() as root, self.settings(PRIVATE_MAIL_ROOT=root):
            self.client.post(location(self.a, "compose"), dict(self.data, recipients=[self.staff.pk],
                attachments=[SimpleUploadedFile("notes.txt", b"notes"), SimpleUploadedFile("omit.txt", b"omit")]))
            source = InternalMail.objects.get()
            file = source.attachments.get(filename="notes.txt")
            self.client.force_login(self.staff)
            forward = location(self.a, "forward", source.pk)
            page = self.client.get(forward)
            self.assertContains(page, "Fwd: Planning")
            self.assertContains(page, "Forwarded message")
            self.assertContains(page, 'name="forward_file"', count=2)
            self.assertNotContains(page, "<script>bad()")
            self.assertNotContains(self.client.get(location(self.a, "reply", source.pk)), 'name="forward_file"')
            payload = dict(self.data, subject="Fwd: Planning", recipients=[self.admin.pk],
                           action="drafts", forward_file=[file.pk])
            self.assertEqual(self.client.post(forward, dict(payload, forward_file=["99999999"])).status_code, 403)
            self.assertRedirects(self.client.post(forward, payload), location(self.a, "drafts"))
            draft = InternalMail.objects.get(folder="drafts")
            copy = draft.attachments.get()
            self.assertNotEqual(copy.storage_key, file.storage_key)
            self.assertEqual(copy.filename, "notes.txt")
            self.assertEqual(source.attachments.count(), 2)
            self.client.force_login(self.admin)
            self.assertEqual(self.client.get(location(self.a, "attachment", copy.pk)).status_code, 404)
            self.client.force_login(self.staff)
            self.assertRedirects(self.client.post(location(self.a, "compose", draft.pk),
                dict(self.data, subject=draft.subject, recipients=[self.admin.pk])), location(self.a, "sent"))
            self.client.force_login(self.admin)
            self.assertEqual(self.client.get(location(self.a, "attachment", file.pk)).status_code, 404)
            result = self.client.get(location(self.a, "attachment", copy.pk))
            self.assertEqual(b"".join(result.streaming_content), b"notes")

    def test_reply_forward_recheck_source_access_on_get_and_post(self):
        self.client.post(location(self.a, "compose"), dict(self.data, recipients=[self.staff.pk]))
        source = InternalMail.objects.get()
        self.client.post(location(self.a, "compose"), dict(self.data, action="drafts"))
        draft = InternalMail.objects.get(folder="drafts")
        for mode in ("reply", "forward"):
            self.client.force_login(self.owner)
            self.assertEqual(self.client.get(location(self.a, mode, draft.pk)).status_code, 404)
            url = location(self.a, mode, source.pk)
            self.client.force_login(self.admin)
            self.assertEqual(self.client.get(url).status_code, 404)
            self.assertEqual(self.client.post(url, self.data).status_code, 404)
            self.client.force_login(self.foreign)
            self.assertEqual(self.client.get(url).status_code, 404)
            self.client.force_login(self.staff)
            self.assertEqual(self.client.get(url).status_code, 200)
            self.sub.suspended_modules.add(KEY)
            self.assertEqual(self.client.post(url, self.data).status_code, 403)
            self.sub.suspended_modules.remove(KEY)
        self.assertEqual(InternalMail.objects.count(), 2)

    def test_selected_workspace_controls_mail_chat_and_files_without_branch(self):
        from apps.core.models import ChatAttachment

        other = create_business_entity(owner=self.owner, code="SECOND", registered_name="Other shop")
        BusinessSubscription.objects.create(business=other, plan=self.sub.plan, starts_at=timezone.now())
        root = reverse("core:communications")
        select = reverse("stores:business_workspace_select")
        with self.settings(ERP_BUSINESS_WORKSPACE_ENABLED=True, OTP_LOGIN_INTEGRATION_ENABLED=False):
            self.assertEqual(self.client.get(root).status_code, 403)
            self.client.post(select, {"business": self.a.pk})
            self.assertRedirects(self.client.get(root), location(self.a, "inbox"))
            response = self.client.get(location(self.a, "chat"))
            self.assertContains(response, "Alpha (A)")
            self.assertNotContains(response, "Switch business")
            self.assertNotContains(response, "Other shop")
            self.client.post(location(self.a, "new-chat"), {"recipients": [self.admin.pk]})
            room = Conversation.objects.get()
            post = ChatPost.objects.create(room=room, author=self.admin, body="First shop only")
            file = ChatAttachment.objects.create(post=post, storage_key="first", filename="draft.txt",
                                                 media_type="text/plain", size=2)
            self.assertContains(self.client.get(location(self.a, "inbox")), "Chat (1 unread conversation)")
            self.client.post(select, {"business": other.pk})
            self.assertRedirects(self.client.get(root), location(other, "inbox"))
            response = self.client.get(location(other, "chat"))
            self.assertNotContains(response, "Chat (1 unread conversation)")
            self.assertNotContains(response, "First shop only")
            for folder in ("people", "attachment", "chat", "compose", "inbox", "sent"):
                self.assertEqual(self.client.get(location(self.a, folder)).status_code, 403)
            self.assertEqual(self.client.get(reverse("core:chat_file", args=[file.pk])).status_code, 404)
            self.assertEqual(self.client.post(location(self.a, "compose"), self.data).status_code, 403)
            url = location(self.a, "chat", room.pk)
            for action in ("seen", "post", "react"):
                self.assertEqual(self.client.post(url, {"action": action, "body": "Blocked"}).status_code, 403)
            self.assertEqual(room.participants.get(user=self.owner).last_seen, 0)
            self.assertEqual(ChatPost.objects.count(), 1)
            self.assertFalse(InternalMail.objects.exists())
