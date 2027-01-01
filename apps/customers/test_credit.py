from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone

from apps.core.test_sidebar import FULL_WORKSPACE, full_workspace
from apps.obligations.models import Receivable
from apps.obligations.services import collect
from apps.stores.business_workspace_session import KEY, current_workspace
from apps.stores.models import Store, BusinessEntity
from apps.treasury.models import FundAccount
from . import credit
from .models import Customer, CustomerCreditPolicy, CustomerPortalProfile


@override_settings(**{**FULL_WORKSPACE, "ERP_CUSTOMER_CREDIT_POLICY_ENABLED": True,
                      "ERP_OBLIGATIONS_ENABLED": True, "ERP_POS_CREDIT_ENABLED": True})
@skipUnlessDBFeature("has_select_for_update")
class CustomerCreditTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner, cls.business, cls.store, cls.plan = full_workspace()
        cls.sibling = Store.objects.create(business_entity=cls.business, code="SECOND", name="Second branch")
        cls.other = BusinessEntity.objects.create(code="OTHER", registered_name="Other minimart")
        cls.foreign = Customer.objects.create(business_entity=cls.other, name="Foreign")
        cls.customer = Customer.objects.create(business_entity=cls.business, name="Demo Ana")
        cls.today = timezone.localdate()

    def enter(self, branch=None):
        self.client.force_login(self.owner)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(reverse("stores:workspace_switch"), {"branch": (branch or self.store).pk})
        return self.client.session[KEY]["revision"]

    def url(self, customer=None):
        return reverse("customer_credit:policy", args=[(customer or self.customer).pk])

    def form_data(self, **extra):
        response = self.client.get(self.url())
        self.assertEqual(response.status_code, 200)
        return {"workspace_revision": response.context["revision"], "version": response.context["version"],
                "classification": "reseller", "credit_enabled": "on", "credit_limit": "5000.00",
                "payment_terms_days": "15", "block_overdue": "on", **extra}

    def debt(self, amount, due, store=None, reference=None):
        return Receivable.objects.create(customer=self.customer, store=store or self.store,
            reference=reference or str(uuid4()), issued_on=self.today-timedelta(days=30),
            due_on=due, amount=amount, actor=self.owner, note="Verified opening balance")

    def configure(self, **kwargs):
        return CustomerCreditPolicy.objects.create(customer=self.customer, classification="reseller",
            credit_enabled=True, credit_limit=5000, payment_terms_days=15, currency_symbol=self.store.currency_symbol,
            updated_by=self.owner, **kwargs)

    def test_owner_configuration_requires_explicit_approval_and_preserves_records(self):
        self.enter()
        self.assertContains(self.client.get(reverse("customers:customer_detail", args=[self.customer.pk])), self.url())
        self.assertContains(self.client.get(self.url()), "Credit not enabled")
        self.assertEqual(self.client.get(self.url(self.foreign)).status_code, 404)
        self.assertEqual(self.client.post(self.url(), self.form_data(credit_limit="0")).status_code, 200)
        self.assertFalse(CustomerCreditPolicy.objects.exists())
        data = self.form_data()
        self.assertEqual(self.client.post(self.url(), {**data, "customer": self.foreign.pk}).status_code, 403)
        self.assertRedirects(self.client.post(self.url(), data), self.url())
        policy = CustomerCreditPolicy.objects.get()
        self.assertEqual((policy.classification, policy.credit_limit, policy.payment_terms_days),
                         ("reseller", Decimal("5000"), 15))
        self.assertEqual(self.client.post(self.url(), data).status_code, 403)
        self.assertEqual(Customer.objects.count(), 2)
        self.assertFalse(Receivable.objects.exists())
        # Existing owner can lower the limit or suspend credit without altering the ledger.
        self.debt(2000, self.today+timedelta(days=5))
        disable = self.form_data(credit_limit="1000")
        disable.pop("credit_enabled")
        self.assertRedirects(self.client.post(self.url(), disable), self.url())
        self.assertEqual(self.client.get(self.url()).context["totals"]["outstanding"], Decimal("2000"))
        self.assertEqual(self.client.get(self.url()).context["available"], Decimal("0"))
        self.assertEqual(Receivable.objects.count(), 1)

    def test_cross_branch_exposure_and_collection_restore_available_credit(self):
        self.enter()
        self.configure()
        a = self.debt(2000, self.today+timedelta(days=10))
        self.debt(1500, self.today+timedelta(days=5), store=self.sibling)
        self.assertEqual(credit.balances(self.customer, self.store.currency_symbol)["outstanding"], Decimal("3500"))
        with self.assertRaisesMessage(credit.CreditError, "exceeds"):
            credit.check_sale(self.customer, self.store, Decimal("1500.01"), self.today)
        credit.check_sale(self.customer, self.store, Decimal("1500"), self.today)
        with self.assertRaisesMessage(credit.CreditError, "payment terms"):
            credit.check_sale(self.customer, self.store, Decimal("100"), self.today+timedelta(days=16))
        account = FundAccount.objects.create(store=self.store, kind="cash", name="Minimart collections")
        scope = current_workspace(self.owner, self.client.session)
        for amount in (500, 200):
            collect(scope, self.owner, receivable=a.pk, account=account.pk, key=uuid4(),
                    amount=amount, reference=str(uuid4()))
        summary = self.client.get(self.url()).context
        self.assertEqual(summary["totals"]["outstanding"], Decimal("2800"))
        self.assertEqual(summary["available"], Decimal("2200"))
        credit.check_sale(self.customer, self.sibling, Decimal("2200"), self.today)
        self.assertEqual(account.balance, Decimal("700"))

    def test_overdue_block_and_currency_scope(self):
        self.enter()
        policy = self.configure()
        self.debt(1000, self.today-timedelta(days=1))
        self.debt(500, self.today)
        self.assertEqual(credit.balances(self.customer, self.store.currency_symbol)["overdue"], Decimal("1000"))
        response = self.client.get(self.url())
        self.assertEqual(response.context["available"], Decimal("0"))
        self.assertContains(response, "Credit blocked · overdue")
        with self.assertRaisesMessage(credit.CreditError, "overdue"):
            credit.check_sale(self.customer, self.store, Decimal("50"), self.today)
        policy.block_overdue = False
        policy.save()
        credit.check_sale(self.customer, self.store, Decimal("3500"), self.today)
        self.sibling.currency_symbol = "USD"
        self.sibling.save(update_fields=["currency_symbol"])
        self.debt(50, self.today, store=self.sibling)
        with self.assertRaisesMessage(credit.CreditError, "currency"):
            credit.check_sale(self.customer, self.store, Decimal("50"), self.today)
        self.assertContains(self.client.get(self.url()), "Review the customer")

    def test_customer_role_and_feature_entitlement_denied(self):
        self.enter()
        self.assertEqual(self.client.get(self.url()).status_code, 200)
        user = get_user_model().objects.create_user(username="credit-buyer", email="credit-buyer@example.test")
        CustomerPortalProfile.objects.create(user=user, portal_only=True)
        self.client.force_login(user)
        self.assertEqual(self.client.get(self.url()).status_code, 403)
        self.enter()
        with override_settings(ERP_CUSTOMER_CREDIT_POLICY_ENABLED=False):
            self.assertEqual(self.client.get(self.url()).status_code, 403)
        self.plan.modules.remove("aes.platform.obligations")
        self.assertEqual(self.client.get(self.url()).status_code, 403)

    def test_database_rejects_enabled_zero_limit(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            CustomerCreditPolicy.objects.create(customer=self.customer, credit_enabled=True,
                currency_symbol=self.store.currency_symbol, updated_by=self.owner)
