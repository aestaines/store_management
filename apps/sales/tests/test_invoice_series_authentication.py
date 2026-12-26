"""Invoice series integration with centralized authentication."""

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts import roles
from apps.accounts.business_access import create_business_entity
from apps.accounts.otp_session import ASSURANCE_KEY
from apps.accounts.services import apply_role
from apps.core.testing import AuthenticatedERPClient, PASSWORD
from apps.sales.models import InvoiceSeries
from apps.stores.models import RegulatoryApproval, Store


User = get_user_model()


@override_settings(
    APP_ENV="test",
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    OTP_LOGIN_INTEGRATION_ENABLED=True,
    OTP_TEST_BYPASS=False,
)
class InvoiceSeriesAuthenticationTests(TransactionTestCase):

    def setUp(self):
        call_command("seed_roles", verbosity=0)

        self.owner = User.objects.create_user(
            username="invoice-auth-owner",
            email="invoice-auth-owner@example.test",
            password=PASSWORD,
        )

        apply_role(self.owner, roles.OWNER)

        self.entity = create_business_entity(
            owner=self.owner,
            code="INV-AUTH",
            registered_name="Invoice Authentication Business",
            tin="123456789",
        )

        self.branch = Store.objects.create(
            name="Invoice Authentication Branch",
            code="INV-AUTH-BR",
            business_entity=self.entity,
        )

        self.approval = RegulatoryApproval.objects.create(
            business_entity=self.entity,
            scope=RegulatoryApproval.Scope.TAXPAYER,
            approval_type="sample_authorization",
            reference_number="INV-AUTH-APP",
            document_reference="private://invoice/authentication",
            status=RegulatoryApproval.Status.VERIFIED,
            is_active=True,
            verified_at=timezone.now(),
            verified_by=self.owner,
        )

        self.user = User.objects.create_user(
            username="invoice-auth-user",
            email="invoice-auth-user@example.test",
            password=PASSWORD,
        )

        self.erp_client = AuthenticatedERPClient()

        self.list_url = reverse("sales:invoice_series_list")
        self.create_url = reverse("sales:invoice_series_create")

    def test_owner_authenticates_with_mandatory_otp(self):
        self.erp_client.sign_in(self.owner)

        self.assertEqual(
            self.erp_client.session["_auth_user_id"],
            str(self.owner.pk),
        )

        self.assertEqual(
            self.erp_client.session[ASSURANCE_KEY]["method"],
            "email_otp",
        )

    def test_verified_owner_can_access_invoice_series(self):
        self.erp_client.sign_in(self.owner)

        response = self.erp_client.get(self.list_url)

        self.assertEqual(response.status_code, 200)

    def test_verified_owner_can_create_invoice_series_draft(self):
        self.erp_client.sign_in(self.owner)

        response = self.erp_client.post(
            self.create_url,
            {
                "business_entity": self.entity.pk,
                "scope": "taxpayer",
                "regulatory_approval": self.approval.pk,
                "document_type": "sales_invoice",
                "prefix": "",
                "suffix": "",
                "number_start": "200",
                "number_end": "299",
                "effective_from": "",
                "effective_until": "",
                "warning_threshold_1": "70",
                "warning_threshold_2": "85",
                "warning_threshold_3": "95",
                "notes": "",
            },
        )

        self.assertEqual(response.status_code, 302)

        self.assertTrue(
            InvoiceSeries.objects.filter(
                business_entity=self.entity,
                number_start=200,
                status="draft",
            ).exists()
        )

    def test_authenticated_user_without_permission_is_denied(self):
        self.erp_client.sign_in(self.user)

        self.assertEqual(
            self.erp_client.session[ASSURANCE_KEY]["method"],
            "password_only",
        )

        response = self.erp_client.get(self.list_url)

        self.assertEqual(response.status_code, 403)

        self.assertEqual(
            self.erp_client.session["_auth_user_id"],
            str(self.user.pk),
        )

    def test_session_assurance_survives_business_requests(self):
        self.erp_client.sign_in(self.owner)

        original_key = self.erp_client.session.session_key
        original_assurance = dict(
            self.erp_client.session[ASSURANCE_KEY]
        )

        for url in (
            self.list_url,
            self.create_url,
            reverse("accounts:profile"),
        ):
            with self.subTest(url=url):
                response = self.erp_client.get(url)

                self.assertEqual(response.status_code, 200)

                self.assertEqual(
                    self.erp_client.session.session_key,
                    original_key,
                )

                self.assertEqual(
                    self.erp_client.session[ASSURANCE_KEY],
                    original_assurance,
                )

    def test_anonymous_user_cannot_access_invoice_series(self):
        anonymous = Client()

        response = anonymous.get(self.list_url)

        self.assertEqual(response.status_code, 302)

        self.assertTrue(
            response.url.startswith(reverse("accounts:login"))
        )

        self.assertNotIn(
            "_auth_user_id",
            anonymous.session,
        )
