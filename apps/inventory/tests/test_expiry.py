import datetime as dt

from django.urls import reverse

from apps.core.factories import make_product, make_store, stock_in
from apps.core.testing import RoleTestCase


class ExpiryTrackingTests(RoleTestCase):
    def setUp(self):
        self.store, self.warehouse = make_store(code="EXP")
        self.product = make_product("Expiry Test Product", expiry=True)
        today = dt.date.today()
        for batch_number, days in (
            ("EXPIRED", -2),
            ("SEVEN", 5),
            ("THIRTY", 20),
            ("SIXTY", 45),
            ("NINETY", 80),
            ("FUTURE", 120),
        ):
            stock_in(
                self.product,
                self.warehouse,
                3,
                batch_number=batch_number,
                expiry=today + dt.timedelta(days=days),
            )

    def test_90_day_filter_includes_batches_up_to_90_days(self):
        self.client.force_login(self.manager)
        response = self.client.get(reverse("inventory:expiry"), {"status": "90"})

        self.assertEqual(response.status_code, 200)
        batch_numbers = {row.batch.batch_number for row in response.context["page_obj"]}
        self.assertEqual(batch_numbers, {"SEVEN", "THIRTY", "SIXTY", "NINETY"})
        self.assertNotContains(response, "FUTURE")
        self.assertNotContains(response, "EXPIRED")

    def test_expired_filter_only_shows_expired_batches(self):
        self.client.force_login(self.manager)
        response = self.client.get(reverse("inventory:expiry"), {"status": "expired"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [row.batch.batch_number for row in response.context["page_obj"]],
            ["EXPIRED"],
        )

    def test_csv_export_respects_selected_expiry_filter(self):
        self.client.force_login(self.manager)
        response = self.client.get(
            reverse("inventory:expiry_export"),
            {"status": "7", "format": "csv"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("text/csv", response["Content-Type"])
        content = response.content.decode("utf-8-sig")
        self.assertIn("SEVEN", content)
        self.assertNotIn("NINETY", content)
        self.assertNotIn("EXPIRED", content)

    def test_excel_and_pdf_exports_are_available(self):
        self.client.force_login(self.manager)
        excel = self.client.get(reverse("inventory:expiry_export"), {"format": "xlsx", "status": "all"})
        pdf = self.client.get(reverse("inventory:expiry_export"), {"format": "pdf", "status": "all"})

        self.assertEqual(excel.status_code, 200)
        self.assertIn("spreadsheetml", excel["Content-Type"])
        self.assertEqual(pdf.status_code, 200)
        self.assertEqual(pdf["Content-Type"], "application/pdf")
        self.assertTrue(pdf.content.startswith(b"%PDF"))

    def test_cashier_cannot_view_expiry_page_or_export(self):
        self.client.force_login(self.cashier)
        self.assertEqual(self.client.get(reverse("inventory:expiry")).status_code, 403)
        self.assertEqual(self.client.get(reverse("inventory:expiry_export")).status_code, 403)


    def test_expiry_summary_counts_are_correct(self):
        self.client.force_login(self.manager)

        response = self.client.get(reverse("inventory:expiry"))

        self.assertEqual(response.status_code, 200)

        summary = {
            item[0]: item[1]
            for item in response.context["summary"]
        }

        self.assertEqual(summary["Batches with expiry dates"], 6)
        self.assertEqual(summary["Expired"], 1)
        self.assertEqual(summary["Expiring in 7 days"], 1)
        self.assertEqual(summary["Expiring in 30 days"], 2)


    def test_expiry_summary_does_not_change_with_period_filter(self):
        self.client.force_login(self.manager)

        all_response = self.client.get(
            reverse("inventory:expiry"),
            {"status": "all"},
        )

        seven_response = self.client.get(
            reverse("inventory:expiry"),
            {"status": "7"},
        )

        self.assertEqual(
            all_response.context["summary"],
            seven_response.context["summary"],
        )

        self.assertEqual(
            all_response.context["page_obj"].paginator.count,
            5,
        )

        self.assertEqual(
            seven_response.context["page_obj"].paginator.count,
            1,
        )