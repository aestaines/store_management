from io import BytesIO
from tempfile import TemporaryDirectory

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import BusinessEntityStaffMembership, User
from apps.core.collaboration import KEY, location
from apps.core.models import (
    BusinessSubscription, ChatAttachment, ChatPost, ChatReaction, Conversation, SubscriptionPlan,
)
from apps.core.registry import synchronize


def upload(name, content):
    return SimpleUploadedFile(name, content, content_type="application/octet-stream")


def image():
    buffer = BytesIO()
    Image.new("RGB", (20, 10), "blue").save(buffer, "PNG")
    return upload("hello.png", buffer.getvalue())


class ChatMediaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        synchronize(dry_run=False)
        cls.owner, cls.staff, cls.other = [User.objects.create_user(n, n + "@example.test")
                                           for n in ("owner", "one", "two")]
        cls.biz = create_business_entity(owner=cls.owner, code="TX", registered_name="Test")
        for user in (cls.staff, cls.other):
            BusinessEntityStaffMembership.objects.create(
                business_entity=cls.biz, user=user, employee_id=user.username, created_by=cls.owner)
        plan = SubscriptionPlan.objects.create(code="test", version=1)
        plan.modules.add(KEY)
        cls.sub = BusinessSubscription.objects.create(business=cls.biz, plan=plan, starts_at=timezone.now())
        cls.room = Conversation.objects.create(business=cls.biz, title="Private team")
        cls.room.members.add(cls.owner, cls.staff)
        cls.url = location(cls.biz, "chat", cls.room.pk)

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        settings = self.settings(PRIVATE_CHAT_ROOT=directory.name)
        settings.enable()
        self.addCleanup(settings.disable)
        self.client.force_login(self.owner)

    def test_photos_documents_and_access(self):
        response = self.client.post(self.url, {"action": "post", "body": "Hello 😍",
                                              "attachments": [image(), upload("notes.txt", b"private notes")]})
        self.assertRedirects(response, self.url)
        photo, document = ChatAttachment.objects.all()
        self.assertContains(self.client.get(self.url), "Hello 😍")
        self.client.force_login(self.staff)
        url = reverse("core:chat_file", args=[photo.pk])
        data = self.client.get(url)
        self.assertEqual(data["Content-Type"], "image/png")
        self.assertIn("no-store", data["Cache-Control"])
        self.assertTrue(b"".join(data.streaming_content).startswith(b"\x89PNG"))
        data = self.client.get(reverse("core:chat_file", args=[document.pk]))
        self.assertIn("attachment", data["Content-Disposition"])
        self.assertEqual(b"".join(data.streaming_content), b"private notes")
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.staff)
        self.sub.suspended_modules.add(KEY)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.sub.suspended_modules.clear()
        BusinessEntityStaffMembership.objects.filter(user=self.staff).update(is_active=False)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_file_only_and_range(self):
        self.client.post(self.url, {"action": "post", "attachments": image()})
        attachment = ChatAttachment.objects.get()
        url = reverse("core:chat_file", args=[attachment.pk])
        part = self.client.get(url, HTTP_RANGE="bytes=1-3")
        self.assertEqual(part.status_code, 206)
        self.assertEqual(b"".join(part.streaming_content), b"PNG")
        self.assertEqual(self.client.get(url, HTTP_RANGE="bytes=9000-").status_code, 416)
        self.assertIn("attachment", self.client.get(url + "?download=1")["Content-Disposition"])

    def test_invalid_upload_keeps_draft_and_rejects_entire_batch(self):
        for bad in ("bad.mp4", "bad.png", "bad.exe", "bad.docx"):
            page = self.client.post(self.url, {"action": "post", "body": "Draft", "attachments": [image(), upload(bad, b"bad")]})
            self.assertContains(page, "Invalid or unsupported")
            self.assertContains(page, "Draft")
        self.client.post(self.url, {"action": "post", "attachments": [image() for _ in range(6)]})
        self.assertFalse(ChatPost.objects.exists())

    def test_react_change_remove_and_scope(self):
        post = ChatPost.objects.create(room=self.room, author=self.owner, body="Hello")
        self.client.force_login(self.staff)
        data = {"action": "react", "post": post.pk, "emoji": "❤️"}
        self.assertEqual(self.client.post(self.url, data, HTTP_X_CHAT="react").status_code, 204)
        self.assertContains(self.client.get(self.url), "❤️ 1")
        data["emoji"] = "🎉"
        self.client.post(self.url, data)
        self.assertEqual(ChatReaction.objects.get().emoji, "🎉")
        self.client.post(self.url, data)
        self.assertFalse(ChatReaction.objects.exists())
        self.assertEqual(self.client.post(self.url, dict(data, emoji="bad")).status_code, 404)
        other = Conversation.objects.create(business=self.biz, title="Other")
        other.members.add(self.staff)
        self.assertEqual(self.client.post(location(self.biz, "chat", other.pk), data).status_code, 404)
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(self.url, data).status_code, 404)

    def test_video_track_and_seeking(self):
        def box(tag, payload):
            return (8 + len(payload)).to_bytes(4, "big") + tag + payload

        def container(handler):
            track = box(b"hdlr", bytes(8) + handler)
            return (box(b"ftyp", b"isom" + bytes(4)) + box(b"moov", box(b"trak", box(b"mdia", track)))
                    + box(b"mdat", b"payload"))

        self.client.post(self.url, {"action": "post", "attachments": upload("audio.mp4", container(b"soun"))})
        self.assertFalse(ChatAttachment.objects.exists())
        self.client.post(self.url, {"action": "post", "attachments": upload("clip.mp4", container(b"vide"))})
        url = reverse("core:chat_file", args=[ChatAttachment.objects.get().pk])
        self.assertContains(self.client.get(self.url), "<video controls")
        response = self.client.get(url, HTTP_RANGE="bytes=-7")
        self.assertEqual(response["Content-Type"], "video/mp4")
        self.assertEqual(b"".join(response.streaming_content), b"payload")
        self.assertIn("attachment", self.client.get(url + "?download=1")["Content-Disposition"])
