import datetime as dt
import shutil
import tempfile
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse

from apps.core.factories import make_store
from apps.core.testing import RoleTestCase
from apps.expenses.models import DEFAULT_CATEGORIES, Expense, ExpenseCategory
from apps.expenses.validators import validate_receipt

PDF = b"%PDF-1.4 fake pdf content"
PNG = b"\x89PNG\r\n\x1a\n fake"


class ValidatorTests(RoleTestCase):
    def test_only_real_pdf_png_jpg_files_are_accepted(self):
        validate_receipt(SimpleUploadedFile("r.pdf", PDF))
        validate_receipt(SimpleUploadedFile("r.PNG", PNG))
        validate_receipt(SimpleUploadedFile("r.jpg", b"\xff\xd8\xff fake"))
        for name, body in (("r.exe", b"MZ"), ("r.pdf", PNG), ("r.png", PDF), ("r.html", b"<script>")):
            with self.assertRaises(ValidationError):
                validate_receipt(SimpleUploadedFile(name, body))

    @override_settings(UPLOAD_MAX_BYTES=10)
    def test_size_limit(self):
        with self.assertRaises(ValidationError):
            validate_receipt(SimpleUploadedFile("r.pdf", PDF))


class ExpenseViewTests(RoleTestCase):
    def setUp(self):
        self.store, _ = make_store()
        call_command("seed_expense_categories", verbosity=0)
        self.rent = ExpenseCategory.objects.get(name="Rent")
        self.media = tempfile.mkdtemp()
        self.override = override_settings(MEDIA_ROOT=self.media)
        self.override.enable()
        self.addCleanup(lambda: (self.override.disable(), shutil.rmtree(self.media, ignore_errors=True)))

    def post(self, **extra):
        data = {"store": self.store.pk, "category": self.rent.pk, "expense_date": dt.date.today().isoformat(), "amount": "12000",
                "payee": "Landlord", "description": "Monthly rent"}
        data.update(extra)
        return self.client.post(reverse("expenses:expense_create"), data)

    def test_default_categories_are_seeded_once(self):
        call_command("seed_expense_categories", verbosity=0)
        self.assertEqual(ExpenseCategory.objects.count(), len(DEFAULT_CATEGORIES))
        self.assertEqual(sorted(c.name for c in ExpenseCategory.objects.all()), sorted(DEFAULT_CATEGORIES))

    def test_add_with_receipt_and_download(self):
        self.client.force_login(self.accountant)
        resp = self.post(receipt=SimpleUploadedFile("rent.pdf", PDF))
        self.assertRedirects(resp, reverse("expenses:expense_list"))
        expense = Expense.objects.get()
        self.assertEqual((expense.amount, expense.created_by), (Decimal("12000.00"), self.accountant))
        download = self.client.get(reverse("expenses:expense_receipt", args=[expense.pk]))
        self.assertEqual(b"".join(download.streaming_content), PDF)

    def test_bad_attachments_amounts_and_dates_are_rejected(self):
        self.client.force_login(self.accountant)
        self.assertEqual(self.post(receipt=SimpleUploadedFile("evil.exe", b"MZ")).status_code, 200)
        self.assertEqual(self.post(amount="0").status_code, 200)
        self.assertEqual(self.post(amount="-5").status_code, 200)
        self.assertEqual(self.post(expense_date=(dt.date.today() + dt.timedelta(days=30)).isoformat()).status_code, 200)
        self.assertFalse(Expense.objects.exists())

    def test_edit_delete_and_list_filters(self):
        self.client.force_login(self.manager)
        self.post()
        self.post(category=ExpenseCategory.objects.get(name="Water").pk, amount="450", description="Water bill")
        expense = Expense.objects.get(description="Monthly rent")
        self.client.post(reverse("expenses:expense_edit", args=[expense.pk]), {
            "store": self.store.pk, "category": self.rent.pk, "expense_date": expense.expense_date.isoformat(), "amount": "13000", "payee": "L", "description": "Monthly rent"})
        expense.refresh_from_db()
        self.assertEqual(expense.amount, Decimal("13000.00"))
        resp = self.client.get(reverse("expenses:expense_list"), {"category": self.rent.pk})
        self.assertEqual([e.pk for e in resp.context["page_obj"]], [expense.pk])
        self.assertEqual(resp.context["summary"][0][1], "\u20b113,000.00")
        self.client.post(reverse("expenses:expense_delete", args=[expense.pk]))
        self.assertEqual(Expense.objects.count(), 1)

    def test_only_expense_roles_may_use_the_module(self):
        for user in (self.cashier, self.inventory, self.purchasing):
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse("expenses:expense_list")).status_code, 403, user.username)

    def test_store_scoped_users_only_see_their_stores_expenses(self):
        other, _ = make_store("OTH", is_default=False)
        self.client.force_login(self.accountant)
        self.post()
        self.post(store=other.pk, description="Other store rent")
        self.accountant.store = self.store
        self.accountant.save()
        resp = self.client.get(reverse("expenses:expense_list"))
        self.assertEqual([e.description for e in resp.context["page_obj"]], ["Monthly rent"])
