import io

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase
from openpyxl import Workbook

from apps.accounts.personnel_import import COLUMNS, parse_upload, safe_export_cell


class PersonnelImportParserTests(SimpleTestCase):
    def csv(self, body, header=COLUMNS):
        return SimpleUploadedFile("staff.csv", (",".join(header) + "\n" + body).encode())

    def test_csv_preserves_employee_identifier(self):
        rows = parse_upload(self.csv("0001,alex,alex@example.test,Alex,Test,cashier,B1,B1\n"))
        self.assertEqual(rows[0]["employee_id"], "0001")
        self.assertEqual(rows[0]["original_row"], 2)

    def test_correction_columns_ignored(self):
        rows = parse_upload(self.csv("0001,alex,alex@example.test,Alex,Test,cashier,B1,B1,old error\n", COLUMNS + ("error_notes",)))
        self.assertNotIn("error_notes", rows[0])

    def test_rejects_bad_header_and_formula(self):
        for upload in (self.csv("x\n", ("username",)), self.csv("=1,alex,a@example.test,A,B,cashier,B1,B1\n")):
            with self.assertRaises(ValidationError):
                parse_upload(upload)

    def test_xlsx_formula_rejected(self):
        book = Workbook()
        book.active.append(COLUMNS)
        book.active.append(["=1", "alex", "a@example.test", "A", "B", "cashier", "B1", "B1"])
        stream = io.BytesIO()
        book.save(stream)
        with self.assertRaises(ValidationError):
            parse_upload(SimpleUploadedFile("staff.xlsx", stream.getvalue()))

    def test_row_limit(self):
        with self.assertRaises(ValidationError):
            parse_upload(self.csv("1,a,a@example.test,A,B,cashier,B1,B1\n" * 501))

    def test_safe_export(self):
        self.assertEqual(safe_export_cell("=1+1"), "'=1+1")
        self.assertEqual(safe_export_cell("ordinary"), "ordinary")



class UserRoleImportTests(TestCase):
    def test_import_aliases_share_the_existing_membership_value(self):
        from apps.accounts.business_access import create_business_entity
        from apps.accounts.models import User
        from apps.accounts.personnel_import_service import _validate
        from apps.accounts.role_display import staff_role_label
        from apps.stores.models import Store

        owner = User.objects.create_user(username="owner", email="owner@example.test")
        entity = create_business_entity(owner=owner, code="A", registered_name="Market")
        Store.objects.create(business_entity=entity, name="Main", code="B1")
        for role in ("User", "Personnel"):
            row = dict(employee_id="EMP-01", username="worker", email="worker@example.com",
                       first_name="Alex", last_name="Test", branch_codes="B1", primary_branch="B1", role=role)
            data, _, _ = _validate(entity, row)
            self.assertEqual(data["role"], "Personnel")
            self.assertEqual(staff_role_label(data["role"]), "User")
        self.assertEqual(staff_role_label("Cashier"), "Cashier")
