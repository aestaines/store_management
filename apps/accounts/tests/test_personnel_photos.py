from io import BytesIO
from PIL import Image
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from apps.accounts.business_access import create_business_entity
from apps.accounts.staff_onboarding import provision_staff_account
from apps.accounts.models import PersonnelPhoto


class PersonnelPhotoTests(TestCase):
    def test_upload_private_retrieval_and_removal(self):
        U = get_user_model()
        owner = U.objects.create_user(username="owner", email="owner@example.com")
        outsider = U.objects.create_user(username="other", email="other@example.com")
        entity = create_business_entity(owner=owner, code="A", registered_name="A")
        m = provision_staff_account(actor=owner, business_entity=entity, username="staff",
                                    email="staff@example.com", role="Cashier", employee_id="E1")
        edit = reverse("accounts:personnel_edit", args=[m.pk])
        photo = reverse("accounts:personnel_photo", args=[m.pk])
        buf = BytesIO()
        Image.new("RGB", (100, 100)).save(buf, "PNG")
        self.client.force_login(owner)
        self.assertEqual(self.client.post(edit, {"employee_id": "E1", "photo": SimpleUploadedFile("p.png", buf.getvalue())}).status_code, 302)
        self.assertTrue(PersonnelPhoto.objects.filter(membership=m).exists())
        self.assertEqual(self.client.get(photo)["Content-Type"], "image/jpeg")
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(photo).status_code, 404)
        self.client.force_login(owner)
        self.assertEqual(self.client.post(edit, {"employee_id": "E1", "remove_photo": "on"}).status_code, 302)
        self.assertEqual(self.client.get(photo).status_code, 404)
