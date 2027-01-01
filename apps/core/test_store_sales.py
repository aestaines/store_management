from io import StringIO
from uuid import uuid4

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.organization.models import JobPositionCapability, JobPositionPageAccess
from apps.sales.models import Payment, PaymentProof, Sale, SaleReturn, SuspendedSale
from . import test_inventory_overview_pilot as fixtures
from .action_registry import SALES, SALES_ACTIONS
from .entitlements import deployment_catalog, required_modules
from .models import CapabilityAction, ModuleResource, PageRoute, RegisteredModule, RegisteredPage, ResourceCapability
from .page_registry import BY_KEY
from .page_action_registry import page_for_action
from .store_sales import PAGES


@override_settings(ERP_STORE_SALES_READ_ENABLED=True, ERP_BUSINESS_WORKSPACE_ENABLED=True,
                   OTP_LOGIN_INTEGRATION_ENABLED=False)
class StoreSalesTests(TestCase):
    MODULE = "aes.retail.inventory"

    def setUp(self):
        fixtures.InventoryOverviewPilotTests.setUp(self)
        self.plan.modules.add(*required_modules(SALES, deployment_catalog()))
        self.pages, self.caps = {}, {}
        module = RegisteredModule.objects.get(pk=SALES)
        for key in PAGES:
            definition = BY_KEY[key]
            page, _ = RegisteredPage.objects.update_or_create(
                key=key, defaults={"module": module, "label": definition.label, "is_active": True})
            for name in definition.routes:
                PageRoute.objects.update_or_create(route_name=name, slug="", defaults={"page": page})
            self.pages[key] = page
        for contract in SALES_ACTIONS:
            resource, _ = ModuleResource.objects.get_or_create(
                module=module, code=contract.resource, defaults={"name": contract.resource})
            action, _ = CapabilityAction.objects.get_or_create(
                code=contract.action, defaults={"name": contract.action})
            cap, _ = ResourceCapability.objects.update_or_create(
                resource=resource, action=action, defaults={"is_active": True})
            self.caps[contract.resource, contract.action] = (cap, page_for_action(contract.key))
        self.enter(self.staff)
        self.sale = Sale.objects.create(store=self.branch, warehouse=self.warehouse, cashier=self.staff,
                                        subtotal=25, total=25, number="OWN-001")

    def enter(self, user):
        self.client.force_login(user)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(self.switch, {"branch": self.branch.pk})

    def allow(self, resource, action="view"):
        cap, key = self.caps[resource, action]
        JobPositionPageAccess.objects.update_or_create(
            position=self.position, page=self.pages[key], defaults={"is_allowed": True})
        return JobPositionCapability.objects.create(position=self.position, capability=cap)

    def test_receipt_permissions_branch_and_audit(self):
        preview = reverse("sales:receipt_copy", args=[self.sale.pk])
        reprint = reverse("sales:receipt_reprint", args=[self.sale.pk])
        pdf = reverse("sales:invoice_pdf", args=[self.sale.pk])
        self.allow("transactions")
        self.assertEqual(self.client.get(preview).status_code, 403)
        self.allow("transactions", "receipt_view")
        page = self.client.get(preview)
        self.assertContains(page, "RECEIPT COPY")
        self.assertNotContains(page, "Reprint receipt")
        self.assertEqual(self.client.get(preview, {"print": 1}).status_code, 403)
        data = {"workspace_revision": page.context["revision"]}
        self.assertEqual(self.client.post(reprint, data).status_code, 403)
        self.assertEqual(self.client.post(pdf, data).status_code, 403)
        self.allow("transactions", "reprint")
        self.allow("transactions", "invoice_pdf")
        self.assertEqual(self.client.post(pdf, data).status_code, 404)
        self.assertEqual(self.client.get(reprint).status_code, 403)
        self.assertEqual(self.client.post(reprint, {"workspace_revision": "old"}).status_code, 403)
        self.assertNotContains(self.client.post(reprint, data), "Reprint requested")
        self.allow("transactions", "print_history")
        self.assertContains(self.client.get(preview), "Reprint requested", count=1)
        peer = Sale.objects.create(store=self.branch, warehouse=self.warehouse, cashier=self.owner,
                                   number="PEER-COPY", subtotal=25, total=25)
        other = Sale.objects.create(store=self.sibling, warehouse=self.sibling_warehouse, cashier=self.staff,
                                    number="OTHER-COPY", subtotal=25, total=25)
        url = reverse("sales:receipt_copy", args=[peer.pk])
        grant = self.allow("transactions", "view_branch")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.allow("transactions", "receipt_branch")
        self.assertContains(self.client.get(url), "PEER-COPY")
        self.assertEqual(self.client.get(reverse("sales:receipt_copy", args=[other.pk])).status_code, 404)
        grant.delete()
        self.assertEqual(self.client.get(url).status_code, 403)
        self.enter(self.owner)
        self.assertContains(self.client.get(preview), "OWN-001")

    def test_page_and_action_are_both_required(self):
        url = reverse("sales:sale_list")
        self.assertEqual(self.client.get(url).status_code, 403)
        grant = self.allow("transactions")
        home = self.client.get(reverse("stores:store_management"))
        self.assertContains(home, url)
        group = next(g for g in home.context["store_groups"] if g["label"] == "Sales")
        self.assertEqual([link["href"] for link in group["links"]], [url])
        self.assertEqual(self.client.post(url).status_code, 403)
        self.assertEqual(self.client.get(url, {"store": self.sibling.pk}).status_code, 403)
        self.assertIn("no-store", self.client.get(url)["Cache-Control"])
        grant.delete()
        self.assertEqual(self.client.get(url).status_code, 403)
        self.allow("transactions")
        JobPositionPageAccess.objects.filter(position=self.position, page=self.pages["sales.transactions"]).delete()
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_branch_access_is_additive_and_revocable(self):
        peer = Sale.objects.create(store=self.branch, warehouse=self.warehouse, cashier=self.owner,
                                   subtotal=25, total=25, number="PEER-001")
        other = Sale.objects.create(store=self.sibling, warehouse=self.sibling_warehouse, cashier=self.staff,
                                    subtotal=25, total=25, number="OTHER-001")
        url = reverse("sales:sale_list")
        detail = reverse("sales:sale_detail", args=[peer.pk])
        extra = self.allow("transactions", "view_branch")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.allow("transactions")
        response = self.client.get(url)
        self.assertContains(response, "PEER-001")
        filtered = self.client.get(url, {"cashier": self.owner.pk})
        self.assertContains(filtered, "PEER-001")
        self.assertNotContains(filtered, "OWN-001")
        self.assertNotContains(self.client.get(url, {"to": "2000-01-01"}), "PEER-001")
        self.assertNotContains(self.client.get(url, {"method": "cash"}), "PEER-001")
        self.assertNotContains(response, "OTHER-001")
        self.assertEqual(self.client.get(reverse("sales:sale_detail", args=[other.pk])).status_code, 404)
        self.assertContains(self.client.get(detail), "PEER-001")
        extra.delete()
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertContains(self.client.get(url), "OWN-001")
        self.assertNotContains(self.client.get(url), "PEER-001")
        self.client.post(self.switch, {"branch": self.sibling.pk})
        self.assertNotContains(self.client.get(url), "OWN-001")
        self.plan.modules.remove(SALES)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_view_only_grants_do_not_authorize_sales_mutations_or_proof_images(self):
        hold = SuspendedSale.objects.create(store=self.branch, warehouse=self.warehouse, cashier=self.staff,
                                             label="LOCAL-HOLD", cart=["PRIVATE-CART"])
        self.allow("held")
        response = self.client.get(reverse("sales:hold_list"))
        self.assertContains(response, "LOCAL-HOLD")
        self.assertNotContains(response, "PRIVATE-CART")
        self.assertEqual(self.client.post(reverse("sales:hold_discard", args=[hold.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("sales:return_list")).status_code, 403)
        self.allow("returns")
        record = SaleReturn.objects.create(sale=self.sale, number="RET-001", created_by=self.staff, reason="Test")
        self.assertContains(self.client.get(reverse("sales:return_list")), "RET-001")
        self.assertContains(self.client.get(reverse("sales:return_detail", args=[record.pk])), "RET-001")
        self.assertEqual(self.client.post(reverse("sales:return_create", args=[self.sale.pk])).status_code, 403)
        payment = Payment.objects.create(sale=self.sale, amount=25, method="gcash")
        proof = PaymentProof.objects.create(store=self.branch, payment=payment, uploaded_by=self.staff,
                                            amount=25, method="gcash", checkout_key=uuid4(), payment_key=uuid4(),
                                            image="private.jpg", reference="SECRET-REF")
        self.allow("payment_proofs")
        response = self.client.get(reverse("sales:payment_proof_list"))
        self.assertContains(response, "OWN-001")
        self.assertNotContains(response, "private.jpg")
        self.assertNotContains(response, "SECRET-REF")
        self.assertEqual(self.client.get(reverse("sales:payment_proof_image", args=[proof.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("sales:payment_proof_approve", args=[proof.pk])).status_code, 403)

    def test_invoice_series_is_owner_only(self):
        url = reverse("sales:invoice_series_list")
        self.allow("invoice_series")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.enter(self.owner)
        self.assertContains(self.client.get(reverse("stores:store_management")), url)
        self.assertContains(self.client.get(url), "Set up invoice series")
        settings_page = self.client.get(reverse("stores:settings"))
        self.assertContains(settings_page, "Open invoice series")
        self.assertContains(settings_page, "Management available")
        self.assertContains(settings_page, reverse("sales:approvals"))
        self.assertEqual(self.client.get(reverse("sales:invoice_series_create")).status_code, 200)

    def test_owner_invoice_manager_can_only_draft_for_current_business(self):
        from django.contrib.auth.models import Permission
        from django.utils import timezone
        from apps.stores.models import RegulatoryApproval
        from apps.sales.models import InvoiceSeries
        self.owner.user_permissions.add(Permission.objects.get(
            content_type__app_label="accounts", codename="manage_invoice_series"))
        self.enter(self.owner)
        approval = RegulatoryApproval.objects.create(
            business_entity=self.business, scope="taxpayer", approval_type="sample_authorization",
            reference_number="LOCAL-APPROVAL", document_reference="private://demo",
            status="verified", is_active=True, verified_at=timezone.now(), verified_by=self.owner)
        url = reverse("sales:invoice_series_create")
        response = self.client.get(url)
        self.assertContains(response, "Save as draft")
        data = dict(workspace_revision=response.context["revision"], regulatory_approval=approval.pk,
                    scope="taxpayer", document_type="sales_invoice", number_start="100", number_end="199",
                    warning_threshold_1="70", warning_threshold_2="85", warning_threshold_3="95")
        self.assertEqual(self.client.post(url, dict(data, business_entity=self.other.pk)).status_code, 403)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        row = InvoiceSeries.objects.get(business_entity=self.business)
        self.assertEqual((row.status, row.next_number), ("draft", 100))
        self.assertEqual(row.numbers_left, 100)
        row.next_number = 200
        self.assertEqual(row.numbers_left, 0)
        self.assertContains(self.client.get(reverse("sales:invoice_series_list")), "Remaining")
        self.assertNotContains(self.client.get(reverse("sales:invoice_series_list"), {"scope": "terminal"}), "sales_invoice")

    def invoice_review_fixture(self):
        from django.contrib.auth.models import Permission
        from django.utils import timezone
        from apps.stores.models import RegulatoryApproval
        from apps.sales.models import InvoiceSeries

        self.owner.user_permissions.add(Permission.objects.get(
            content_type__app_label="accounts", codename="manage_invoice_series"))
        self.enter(self.owner)
        approval = RegulatoryApproval.objects.create(
            business_entity=self.business, scope="taxpayer", approval_type="sample_authorization",
            reference_number="REVIEW-TEST", document_reference="private://review-test",
            status="verified", is_active=True, verified_at=timezone.now(), verified_by=self.owner)
        row = InvoiceSeries.objects.create(
            business_entity=self.business, scope="branch", store=self.branch, regulatory_approval=approval,
            document_type="sales_invoice", number_start=100, number_end=199, next_number=100)
        detail = reverse("sales:invoice_series_detail", args=[row.pk])
        return row, detail

    def test_unrelated_document_does_not_supply_pos_numbers(self):
        row, detail = self.invoice_review_fixture()
        row.document_type = "abc"
        row.save()
        index = reverse("sales:invoice_series_list")
        with self.settings(ERP_INVOICE_BUSINESS_IDS=set()):
            response = self.client.get(index)
            self.assertContains(response, "POS invoice numbering is off")
            self.assertContains(response, "Not used by POS")
        with self.settings(ERP_INVOICE_BUSINESS_IDS={self.business.pk}):
            self.assertContains(self.client.get(index), "POS invoice numbering is on")
            self.assertContains(self.client.get(detail), "POS checkout does not use this document type")
        form = self.client.get(reverse("sales:invoice_series_create")).context["form"]
        self.assertEqual(form.initial["document_type"], "sales_invoice")

    def test_invoice_lifecycle_preserves_numbers_and_requires_current_review(self):
        from apps.stores.models import POSTerminal

        row, detail = self.invoice_review_fixture()
        POSTerminal.objects.create(store=self.branch, code="A", name="Local desk")
        POSTerminal.objects.create(store=self.sibling, code="B", name="Sibling desk")
        self.assertContains(self.client.get(reverse("sales:invoice_series_list")), detail)
        response = self.client.get(detail)
        self.assertContains(response, "Local desk")
        self.assertNotContains(response, "Sibling desk")
        self.assertNotContains(response, "private://")
        for action, expected in (("activate", "active"), ("suspend", "suspended"), ("close", "closed")):
            url = reverse("sales:invoice_series_action", args=[row.pk, action])
            data = dict(workspace_revision=response.context["revision"], version=response.context["version"])
            self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(self.client.post(url, dict(data, version="stale")).status_code, 403)
            self.assertEqual(self.client.post(url, dict(data, workspace_revision="old")).status_code, 403)
            if action != "activate":
                self.assertEqual(self.client.post(url, data).status_code, 302)
                row.refresh_from_db()
                self.assertNotEqual(row.status, expected)
                data["reason"] = "Configuration review"
            self.assertRedirects(self.client.post(url, data), detail, fetch_redirect_response=False)
            row.refresh_from_db()
            self.assertEqual((row.status, row.next_number), (expected, 100))
            self.assertEqual(self.client.post(url, data).status_code, 403)
            response = self.client.get(detail)
        self.assertContains(response, "No status changes available")

    def test_invoice_effective_status_matches_pos_and_keeps_lifecycle(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.sales.invoice_allocation import readiness
        from apps.sales.models import InvoiceSeries, SaleInvoice
        from apps.stores.models import POSTerminal

        row, detail = self.invoice_review_fixture()
        terminal = POSTerminal.objects.create(store=self.branch, code="EX", name="Expiry desk")
        today = timezone.localdate()
        yesterday = today - timedelta(days=1)
        tomorrow = today + timedelta(days=1)
        index = reverse("sales:invoice_series_list")
        response = self.client.get(detail)
        activation = reverse("sales:invoice_series_action", args=[row.pk, "activate"])
        self.assertEqual(self.client.post(activation, dict(
            workspace_revision=response.context["revision"], version=response.context["version"])).status_code, 302)
        row.refresh_from_db()
        self.assertEqual(row.status, "active")
        original_cursor = row.next_number
        approval = row.regulatory_approval
        with self.settings(ERP_INVOICE_BUSINESS_IDS={self.business.pk}):
            for series_end, approval_end, series_start, approval_start, active, expected, reason in (
                (today, today, today, today, True, "active", ""),
                (yesterday, today, None, None, True, "expired", "series has expired"),
                (today, yesterday, None, None, True, "expired", "approval has expired"),
                (None, None, tomorrow, None, True, "upcoming", "not yet effective"),
                (None, None, None, tomorrow, True, "upcoming", "not yet effective"),
                (None, None, None, None, False, "unavailable", "not verified and active"),
            ):
                with self.subTest(expected=expected, reason=reason):
                    InvoiceSeries.objects.filter(pk=row.pk).update(
                        effective_until=series_end, effective_from=series_start)
                    type(approval).objects.filter(pk=approval.pk).update(
                        valid_until=approval_end, valid_from=approval_start, is_active=active)
                    message = readiness(self.branch, terminal)
                    if reason:
                        self.assertIn(reason, message)
                    else:
                        self.assertEqual(message, "")
                    review = self.client.get(detail)
                    self.assertEqual(review.context["series"].effective_status, expected)
                    self.assertContains(review, expected.capitalize())
                    if reason:
                        self.assertContains(review, reason)
                        self.assertNotContains(self.client.get(index, {"status": "active"}), detail)
                    if expected == "expired":
                        self.assertContains(review, "Renewal required")
                    self.assertContains(self.client.get(index, {"status": expected}), detail)
                    row.refresh_from_db()
                    self.assertEqual((row.status, row.next_number), ("active", original_cursor))
            self.assertFalse(SaleInvoice.objects.exists())
        # Recorded closure takes precedence over calendar status.
        InvoiceSeries.objects.filter(pk=row.pk).update(status="closed", effective_until=yesterday)
        self.assertEqual(self.client.get(detail).context["series"].effective_status, "closed")
        self.assertNotContains(self.client.get(index, {"status": "expired"}), detail)

    def test_invoice_review_denies_wrong_scope_expired_approval_and_staff(self):
        from datetime import timedelta
        from django.utils import timezone

        row, detail = self.invoice_review_fixture()
        url = reverse("sales:invoice_series_action", args=[row.pk, "activate"])
        approval = row.regulatory_approval
        approval.valid_until = timezone.localdate() - timedelta(days=1)
        approval.save()
        response = self.client.get(detail)
        data = dict(workspace_revision=response.context["revision"], version=response.context["version"])
        self.assertEqual(self.client.post(url, data).status_code, 302)
        row.refresh_from_db()
        self.assertEqual(row.status, "draft")
        row.store = self.sibling
        row.save()
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertEqual(self.client.post(url, data).status_code, 404)
        row.store = self.branch
        row.save()
        self.allow("invoice_series")
        self.enter(self.staff)
        self.assertEqual(self.client.get(detail).status_code, 403)
        self.assertEqual(self.client.post(url, data).status_code, 403)

    def test_owner_invoice_diagnostic_read_only_and_disabled(self):
        def check():
            out = StringIO()
            call_command("check_invoice_access", self.owner.username, self.business.code, stdout=out)
            return out.getvalue()

        self.assertIn("Management available", check())
        with self.settings(ERP_STORE_SALES_READ_ENABLED=False):
            self.assertIn("Invoice series hidden", check())
        self.invoice_review_fixture()
        self.assertIn("Management available", check())
        self.plan.modules.remove(SALES)
        self.assertIn("Invoice series hidden", check())

    def test_approval_terminal_scope_and_switch_back_to_branch(self):
        from apps.stores.models import POSTerminal, RegulatoryApproval

        self.enter(self.owner)
        local = POSTerminal.objects.create(store=self.branch, code="POS1", name="Local register")
        other = POSTerminal.objects.create(store=self.sibling, code="POS1", name="Other register")
        new = reverse("sales:approval_new")
        response = self.client.get(new)
        self.assertContains(response, "Local register")
        self.assertNotContains(response, "Other register")
        data = dict(workspace_revision=response.context["revision"], scope="terminal",
                    approval_type="Authorization", reference_number="TILL-1", document_reference="ref")
        for invalid in (data, dict(data, terminal=other.pk), dict(data, terminal=local.pk, scope="branch"),
                        dict(data, terminal=local.pk, scope="taxpayer")):
            rejected = self.client.post(new, invalid)
            self.assertEqual(rejected.status_code, 200)
            self.assertIn("terminal", rejected.context["form"].errors)
        self.assertFalse(RegulatoryApproval.objects.filter(reference_number="TILL-1").exists())
        self.assertEqual(self.client.post(new, dict(data, terminal=local.pk)).status_code, 302)
        row = RegulatoryApproval.objects.get(reference_number="TILL-1")
        self.assertEqual((row.scope, row.store, row.terminal), ("terminal", self.branch, local))
        edit = reverse("sales:approval_edit", args=[row.pk])
        self.assertEqual(self.client.get(edit).context["form"].initial["terminal"], local.pk)
        response = self.client.post(edit, dict(data, scope="branch", version=row.updated_at.isoformat()))
        self.assertEqual(response.status_code, 302)
        row.refresh_from_db()
        self.assertEqual((row.scope, row.store, row.terminal), ("branch", self.branch, None))

    def submit_approval(self):
        from apps.stores.models import RegulatoryApproval
        url = reverse("sales:approval_new")
        response = self.client.get(url)
        self.assertContains(response, "Submit for review")
        data = dict(scope="branch", approval_type="Authorization", reference_number="LOCAL-1",
                    document_reference="private-test", workspace_revision=response.context["revision"])
        self.assertEqual(self.client.post(url, dict(data, store=self.sibling.pk)).status_code, 403)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        return RegulatoryApproval.objects.get(reference_number="LOCAL-1")

    def decide(self, row, action, **changes):
        response = self.client.get(reverse("sales:approvals"))
        self.assertEqual(response.status_code, 200)
        data = dict(workspace_revision=response.context["revision"], version=row.updated_at.isoformat())
        url = reverse("sales:approval_action", args=[row.pk, action])
        result = self.client.post(url, dict(data, **changes))
        row.refresh_from_db()
        return result.status_code

    def test_staff_approval_handoff_and_owner_activation(self):
        from apps.sales.models import InvoiceSeries
        url = reverse("sales:approvals")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.allow("regulatory")
        self.assertContains(self.client.get(reverse("stores:store_management")), url)
        self.assertEqual(self.client.get(reverse("sales:approval_new")).status_code, 403)
        self.allow("regulatory", "prepare")
        row = self.submit_approval()
        self.assertEqual((row.status, row.store, row.prepared_by), ("pending", self.branch, self.staff))
        self.allow("regulatory", "verify")
        self.assertEqual(self.decide(row, "verify"), 403)
        self.assertEqual(self.decide(row, "activate"), 403)
        self.enter(self.owner)
        self.assertEqual(self.decide(row, "verify", version="old"), 403)
        self.assertEqual(self.decide(row, "verify"), 302)
        self.assertEqual(row.status, "verified")
        self.assertFalse(row.is_active)
        self.assertEqual(self.decide(row, "activate"), 302)
        self.assertTrue(row.is_active)
        self.enter(self.staff)
        draft = reverse("sales:approval_series", args=[row.pk])
        self.assertEqual(self.client.get(draft).status_code, 403)
        self.allow("regulatory", "draft_series")
        response = self.client.get(draft)
        self.assertContains(response, "Save as draft")
        data = dict(workspace_revision=response.context["revision"], version=response.context["version"],
                    scope="branch", document_type="sales_invoice", number_start=100, number_end=199,
                    warning_threshold_1=70, warning_threshold_2=85, warning_threshold_3=95)
        self.assertEqual(self.client.post(draft, data).status_code, 302)
        item = InvoiceSeries.objects.get(regulatory_approval=row)
        self.assertEqual((item.store, item.status), (self.branch, "draft"))
        self.assertEqual(self.client.get(reverse("sales:invoice_series_detail", args=[item.pk])).status_code, 403)
        self.enter(self.owner)
        detail = self.client.get(reverse("sales:invoice_series_detail", args=[item.pk]))
        activate = reverse("sales:invoice_series_action", args=[item.pk, "activate"])
        self.assertEqual(self.client.post(activate, dict(workspace_revision=detail.context["revision"],
                                                       version=detail.context["version"])).status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.status, "active")
        self.assertEqual(self.decide(row, "revoke", notes="Replacement required"), 302)
        item.refresh_from_db()
        self.assertEqual((row.status, item.status), ("revoked", "suspended"))

    def test_review_grant_and_branch_isolation(self):
        self.enter(self.owner)
        row = self.submit_approval()
        self.assertEqual(self.decide(row, "verify"), 302)
        self.assertEqual(row.status, "pending")
        self.enter(self.staff)
        self.allow("regulatory")
        self.assertEqual(self.decide(row, "verify"), 403)
        self.allow("regulatory", "verify")
        self.assertEqual(self.decide(row, "verify"), 302)
        self.assertEqual(row.verified_by, self.staff)
        self.assertEqual(self.decide(row, "activate"), 403)
        row.store = self.sibling
        row.save()
        self.assertNotContains(self.client.get(reverse("sales:approvals")), "LOCAL-1")
        edit = reverse("sales:approval_edit", args=[row.pk])
        self.assertEqual(self.client.get(edit).status_code, 403)
        self.allow("regulatory", "prepare")
        self.assertEqual(self.client.get(edit).status_code, 404)
        self.enter(self.owner)
        self.assertEqual(self.decide(row, "activate"), 404)
        self.assertEqual(self.client.post(reverse("stores:regulatory_approval_action",
                                                  args=[row.pk, "activate"])).status_code, 403)

    def test_owner_evidence_and_foreign_business_boundaries(self):
        from apps.stores.models import RegulatoryApproval
        self.enter(self.owner)
        row = self.submit_approval()
        self.assertEqual(self.decide(row, "verify", notes="Checked against signed copy"), 302)
        self.assertEqual(row.status, "verified")
        self.assertFalse(row.is_active)
        self.assertEqual(self.decide(row, "activate"), 302)
        self.assertTrue(row.is_active)
        foreign = RegulatoryApproval.objects.create(
            business_entity=self.other, scope="taxpayer", approval_type="Authorization",
            reference_number="FOREIGN-APPROVAL", document_reference="private-foreign")
        self.assertNotContains(self.client.get(reverse("sales:approvals")), "FOREIGN-APPROVAL")
        self.assertEqual(self.decide(foreign, "verify", notes="Review"), 404)
        self.assertEqual(foreign.status, "draft")
        self.assertEqual(self.decide(row, "deactivate"), 302)
        self.assertFalse(row.is_active)
        self.assertNotContains(self.client.get(reverse("sales:invoice_series_create")), "LOCAL-1")

    def test_staff_cannot_submit_taxpayer_scope_or_keep_revoked_access(self):
        from apps.stores.models import RegulatoryApproval
        self.allow("regulatory")
        grant = self.allow("regulatory", "prepare")
        url = reverse("sales:approval_new")
        response = self.client.get(url)
        data = dict(scope="taxpayer", approval_type="Authorization", reference_number="STAFF-1",
                    document_reference="private-test", workspace_revision=response.context["revision"])
        self.assertEqual(self.client.post(url, data).status_code, 200)
        self.assertFalse(RegulatoryApproval.objects.filter(reference_number="STAFF-1").exists())
        grant.delete()
        self.assertEqual(self.client.post(url, dict(data, scope="branch")).status_code, 403)

    def test_upgrade_active_transactions_preserves_existing_grants(self):
        from django.core.management.base import CommandError
        names = ["sales:receipt_copy", "sales:receipt_reprint", "sales:invoice_pdf"]
        grant = self.allow("transactions")
        routes = PageRoute.objects.filter(route_name__in=names)
        routes.delete()
        preview = StringIO()
        call_command("register_receipt_routes", stdout=preview)
        self.assertIn("Preview 3 receipt route(s)", preview.getvalue())
        self.assertFalse(routes.exists())
        conflict = PageRoute.objects.create(route_name=names[-1], slug="", page=self.pages["sales.returns"])
        with self.assertRaises(CommandError):
            call_command("register_receipt_routes", apply=True, stdout=StringIO())
        self.assertEqual(routes.count(), 1)
        conflict.delete()
        for count in (3, 0):
            output = StringIO()
            call_command("register_receipt_routes", apply=True, stdout=output)
            self.assertIn(f"Applied {count} receipt route(s)", output.getvalue())
        self.assertEqual(routes.filter(page_id="sales.transactions", slug="").count(), 3)
        grant.refresh_from_db()
        self.assertEqual(self.client.get(reverse("sales:sale_list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("sales:receipt_copy", args=[self.sale.pk])).status_code, 403)

    def test_kitchen_branch_scope(self):
        from apps.sales.models import KitchenTicket
        from apps.stores.business_workspace_session import current_workspace
        other = Sale.objects.create(store=self.sibling, warehouse=self.sibling_warehouse, cashier=self.staff,
                                    subtotal=25, total=25, number="OTHER-001")
        ticket = KitchenTicket.objects.create(sale=other)
        grant = self.allow("kitchen")
        queue = reverse("sales:kitchen")
        self.assertContains(self.client.get(reverse("stores:store_management")), queue)
        response = self.client.get(queue, {"feed": "1", "branch": self.sibling.pk})
        self.assertEqual(response.json()["orders"], [])
        self.assertFalse(response.json()["prepare"])
        self.allow("kitchen", "prepare")
        revision = current_workspace(self.staff, self.client.session).revision
        url = reverse("sales:kitchen_prepare", args=[ticket.pk])
        self.assertEqual(self.client.post(url, dict(version=1, revision=revision)).status_code, 404)
        grant.delete()
        self.assertEqual(self.client.get(queue).status_code, 403)

    def test_prepare_preview(self):
        out = StringIO()
        call_command("prepare_store_sales", stdout=out)
        self.assertIn("7 pages, 30 actions, 0 changes. No grants assigned.", out.getvalue())

    def return_cart(self):
        from apps.sales.models import SaleItem, SaleItemAllocation
        self.allow("returns")
        self.allow("returns", "request")
        self.allow("transactions")
        self.item = SaleItem.objects.create(
            sale=self.sale, variant=self.variant, sku="PIL-LOCAL", product_name="Rice", unit="pu",
            quantity=2, unit_price="12.50", gross_amount=25, net_amount=25, line_total=25)
        SaleItemAllocation.objects.create(item=self.item, base_quantity=2)
        self.queue = reverse("sales:return_start")
        self.form = reverse("sales:return_create", args=[self.sale.pk])
        self.assertContains(self.client.get(reverse("sales:return_list")), self.queue)
        self.assertRedirects(self.client.get(self.queue, {"number": self.sale.number}), self.form,
                             fetch_redirect_response=False)
        response = self.client.get(self.form)
        self.assertContains(response, "Submit for review")
        return {"workspace_revision": response.context["revision"], "snapshot": response.context["snapshot"],
                "reason": "Wrong size", "refund_method": "cash", f"qty_{self.item.pk}": "1",
                f"condition_{self.item.pk}": "resellable", f"restock_{self.item.pk}": "on"}

    def test_independent_return_and_single_posting(self):
        from apps.inventory.models import StockLevel
        from apps.sales.models import CashRefund, ReturnRequest, ShiftPolicy
        ShiftPolicy.objects.create(business=self.business, enabled=True)
        cart = self.return_cart()
        stock = StockLevel.objects.get(variant=self.variant, warehouse=self.warehouse)
        self.assertEqual(self.client.post(self.form, cart).status_code, 302)
        row = ReturnRequest.objects.get()
        self.assertEqual(str(row.amount), "12.50")
        self.assertEqual(self.client.post(self.form, cart).status_code, 400)
        decision = dict(proposal=row.pk, decision="approve", workspace_revision=cart["workspace_revision"])
        self.assertEqual(self.client.post(self.queue, decision).status_code, 403)
        self.allow("returns", "approve")
        self.assertEqual(self.client.post(self.queue, decision).status_code, 403)
        self.assertFalse(SaleReturn.objects.exists())
        stock.refresh_from_db()
        self.assertEqual(stock.quantity, 3)
        self.enter(self.owner)
        page = self.client.get(self.queue)
        self.assertContains(page, "Approve refund")
        self.assertContains(self.client.get(reverse("core:notifications"), {
            "actions": 1, "revision": page.context["revision"]}), "Review sales returns")
        decision["workspace_revision"] = page.context["revision"]
        response = self.client.post(self.queue, decision)
        self.assertEqual(response.status_code, 302)
        row.refresh_from_db()
        self.assertEqual(row.reviewer, self.owner)
        self.assertEqual(row.result.refund_amount, row.amount)
        payout = CashRefund.objects.get(returned=row.result)
        self.assertEqual(payout.store, self.branch)
        self.assertIsNone(payout.event_id)
        self.assertContains(self.client.get(response.url), "Awaiting cash payout")
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.status, Sale.Status.PARTIAL)
        self.assertEqual(self.client.post(self.queue, decision).status_code, 403)
        self.assertEqual(SaleReturn.objects.count(), 1)
        stock.refresh_from_db()
        self.assertEqual(stock.quantity, 4)
        self.enter(self.staff)
        self.assertContains(self.client.get(reverse("sales:return_list")), row.result.number)

    def test_return_scope_revoke_and_reject(self):
        from apps.sales.models import ReturnRequest
        cart = self.return_cart()
        self.assertEqual(self.client.post(self.form, dict(cart, workspace_revision="old")).status_code, 403)
        for qty in ("3", "0.5", "-1", "NaN"):
            bad = {**cart, f"qty_{self.item.pk}": qty}
            self.assertEqual(self.client.post(self.form, bad).status_code, 400)
        self.assertFalse(ReturnRequest.objects.exists())
        other = Sale.objects.create(store=self.sibling, warehouse=self.sibling_warehouse, cashier=self.staff,
                                    subtotal=10, total=10, number="OTHER-002")
        self.assertEqual(self.client.get(reverse("sales:return_create", args=[other.pk])).status_code, 404)
        cart[f"condition_{self.item.pk}"] = "damaged"
        self.assertEqual(self.client.post(self.form, cart).status_code, 302)
        row = ReturnRequest.objects.get()
        self.assertFalse(row.lines[0]["restock"])
        row.requester = self.owner
        row.save(update_fields=["requester"])
        grant = self.allow("returns", "approve")
        self.assertContains(self.client.get(self.queue), "Reject request")
        decision = dict(proposal=row.pk, decision="reject", reason="Incorrect item",
                        workspace_revision=cart["workspace_revision"])
        grant.delete()
        self.assertEqual(self.client.post(self.queue, decision).status_code, 403)
        self.allow("returns", "approve")
        self.assertEqual(self.client.post(self.queue, decision).status_code, 302)
        row.refresh_from_db()
        self.assertEqual(row.rejection, "Incorrect item")
        self.assertEqual(row.reviewer, self.staff)
        self.assertFalse(SaleReturn.objects.exists())
        self.item.refresh_from_db()
        self.assertEqual(self.item.returned_quantity, 0)

    def proof_fixture(self):
        from io import BytesIO
        from unittest.mock import patch
        from django.core.files.base import ContentFile
        from django.core.files.storage import InMemoryStorage
        from PIL import Image

        storage = patch.object(PaymentProof._meta.get_field("image"), "storage", InMemoryStorage())
        storage.start()
        self.addCleanup(storage.stop)
        data = BytesIO()
        Image.new("RGB", (2, 2), "white").save(data, "PNG")
        self.png = data.getvalue()
        self.sale.cashier = self.owner
        self.sale.save(update_fields=["cashier"])
        payment = Payment.objects.create(sale=self.sale, amount=25, method="gcash", reference="TEST-REF")
        self.proof = PaymentProof.objects.create(
            store=self.branch, payment=payment, uploaded_by=self.owner, amount=25, method="gcash",
            checkout_key=uuid4(), payment_key=uuid4(), image=ContentFile(self.png, name="test.png"),
            reference=payment.reference)
        self.detail, self.image, self.approve, self.reject = (
            reverse("sales:payment_proof_" + suffix, args=[self.proof.pk])
            for suffix in ("detail", "image", "approve", "reject"))
        self.allow("payment_proofs")
        self.image_grant = self.allow("payment_proofs", "view_image")

    def decision_data(self):
        response = self.client.get(self.detail)
        self.assertEqual(response.status_code, 200, response.content[:300])
        return {"workspace_revision": response.context["revision"], "snapshot": response.context["snapshot"]}

    def test_proof_private_image_and_independent_approval(self):
        from apps.audit_logs.models import AuditLog
        self.proof_fixture()
        self.assertEqual(self.client.get(self.image).status_code, 404)
        self.allow("payment_proofs", "view_branch")
        self.assertContains(self.client.get(reverse("sales:payment_proof_list")), self.detail)
        response = self.client.get(self.image)
        self.assertEqual(response.content, self.png)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(response["Content-Type"], "image/png")
        self.assertNotContains(self.client.get(self.detail), "Verify payment proof")
        data = self.decision_data()
        self.assertEqual(self.client.post(self.approve, data).status_code, 403)
        from apps.stores.business_workspace_session import KEY
        alerts = reverse("core:notifications")
        query = {"actions": 1, "revision": self.client.session[KEY]["revision"]}
        self.assertNotContains(self.client.get(alerts, query), self.detail)
        self.allow("payment_proofs", "approve")
        self.assertContains(self.client.get(alerts, query), self.detail)
        self.assertContains(self.client.get(self.detail), "Verify payment proof")
        self.assertEqual(self.client.post(self.reject, dict(data, reason="Wrong")).status_code, 403)
        self.assertEqual(self.client.post(self.approve, dict(data, workspace_revision="old")).status_code, 403)
        self.image_grant.delete()
        self.assertNotContains(self.client.get(alerts, query), self.detail)
        self.assertEqual(self.client.post(self.approve, data).status_code, 403)
        self.assertEqual(self.client.get(self.image).status_code, 403)
        self.allow("payment_proofs", "view_image")
        self.assertRedirects(self.client.post(self.approve, data), self.detail)
        self.proof.refresh_from_db()
        self.assertEqual(self.proof.status, "verified")
        self.assertEqual(self.client.post(self.approve, data).status_code, 403)
        self.assertEqual(AuditLog.objects.filter(record_type=self.proof._meta.label, record_id=str(self.proof.pk),
                                                 user=self.staff, new_values__status="verified").count(), 1)

    def test_proof_rejection_and_scope_checks(self):
        self.proof_fixture()
        self.allow("payment_proofs", "view_branch")
        self.allow("payment_proofs", "reject")
        self.allow("payment_proofs", "approve")
        data = self.decision_data()
        self.proof.uploaded_by = self.staff
        self.proof.save(update_fields=["uploaded_by"])
        self.assertEqual(self.client.post(self.reject, dict(data, reason="No")).status_code, 403)
        self.proof.uploaded_by = self.owner
        self.proof.save(update_fields=["uploaded_by"])
        self.proof.payment.amount = 24
        self.proof.payment.save(update_fields=["amount"])
        self.assertEqual(self.client.post(self.approve, data).status_code, 403)
        data = self.decision_data()
        self.assertNotContains(self.client.get(self.detail), "Verify payment proof")
        self.assertEqual(self.client.post(self.approve, data).status_code, 403)
        self.client.post(self.reject, dict(data, reason="  "))
        self.proof.refresh_from_db()
        self.assertEqual(self.proof.status, "pending")
        self.assertRedirects(self.client.post(self.reject, dict(data, reason="Amount differs")), self.detail)
        self.assertContains(self.client.get(self.detail), "Amount differs")
        self.proof.refresh_from_db()
        self.assertEqual(self.proof.status, "rejected")
        self.client.post(self.switch, {"branch": self.sibling.pk})
        self.assertEqual(self.client.get(self.image).status_code, 404)
        self.assertEqual(self.client.get(self.detail).status_code, 404)


    def test_transaction_product_terminal_and_local_day_filters(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.stores.models import POSTerminal
        self.return_cart()
        terminal = POSTerminal.objects.create(store=self.branch, name="Local till", code="LT")
        other = POSTerminal.objects.create(store=self.sibling, name="Outside till", code="OT")
        self.sale.terminal = terminal
        self.sale.save(update_fields=["terminal"])
        day = timezone.localdate(self.sale.created_at)
        url = reverse("sales:sale_list")
        for q in ("Rice", "PIL-LOCAL"):
            response = self.client.get(url, {"q": q, "terminal": terminal.pk, "from": day,
                                             "to": day, "price_type": "retail"})
            self.assertContains(response, "OWN-001")
            self.assertNotContains(response, "Outside till")
        for params in ({"to": day - timedelta(days=1)}, {"from": "wrong"}, {"price_type": "wholesale"}):
            self.assertNotContains(self.client.get(url, params), "OWN-001")
        self.assertEqual(self.client.get(url, {"terminal": other.pk}).status_code, 403)
        self.assertEqual(self.client.get(url + "?terminal=1&terminal=").status_code, 403)

    def test_held_and_proof_filters_do_not_expose_sensitive_data(self):
        self.allow("held")
        SuspendedSale.objects.create(store=self.branch, warehouse=self.warehouse, cashier=self.staff,
                                     label="HOLD-SEVEN", cart=["PRIVATE-CART"])
        url = reverse("sales:hold_list")
        response = self.client.get(url, {"location": self.warehouse.pk, "price_type": "retail"})
        self.assertContains(response, "HOLD-SEVEN")
        self.assertNotContains(response, "PRIVATE-CART")
        self.assertNotContains(self.client.get(url, {"price_type": "wholesale"}), "HOLD-SEVEN")
        self.assertEqual(self.client.get(url, {"held_by": self.owner.pk}).status_code, 403)
        self.assertEqual(self.client.get(url, {"location": self.sibling_warehouse.pk}).status_code, 403)
        self.allow("payment_proofs")
        payment = Payment.objects.create(sale=self.sale, amount=25, method="maya")
        PaymentProof.objects.create(store=self.branch, payment=payment, uploaded_by=self.staff,
                                    method="maya", amount=25, checkout_key=uuid4(), payment_key=uuid4(),
                                    image="private.jpg", reference="PRIVATE-PAYMENT")
        url = reverse("sales:payment_proof_list")
        result = self.client.get(url, {"method": "maya"})
        self.assertContains(result, "OWN-001")
        self.assertNotContains(result, "PRIVATE-PAYMENT")
        self.assertNotContains(result, "private.jpg")
        self.assertNotContains(self.client.get(url, {"method": "cash"}), "OWN-001")
        self.assertNotContains(self.client.get(url, {"to": "2000-01-01"}), "OWN-001")

    def test_return_request_and_posted_filters(self):
        data = self.return_cart()
        self.assertEqual(self.client.post(self.form, data).status_code, 302)
        result = self.client.get(self.queue, {"q": "OWN", "status": "pending"})
        self.assertContains(result, "OWN-001")
        self.assertNotContains(self.client.get(self.queue, {"status": "approved"}), "OWN-001")
        self.assertNotContains(self.client.get(self.queue, {"to": "2000-01-01"}), "OWN-001")
        SaleReturn.objects.create(sale=self.sale, number="RET-FILTER", created_by=self.staff,
                                  reason="Test", refund_method="card")
        url = reverse("sales:return_list")
        self.assertContains(self.client.get(url, {"refund_method": "card"}), "RET-FILTER")
        self.assertNotContains(self.client.get(url, {"refund_method": "cash"}), "RET-FILTER")

    @override_settings(ERP_STORE_INVENTORY_ENABLED=True, ERP_INVENTORY_OVERVIEW_PILOT_ENABLED=True)
    def test_posting_check_requires_access_and_handles_no_restock(self):
        from apps.inventory.models import StockMovement
        from apps.sales.models import SaleReturnItem
        from .store_inventory import operation
        self.return_cart()
        detail = reverse("sales:sale_detail", args=[self.sale.pk])
        self.assertNotContains(self.client.get(detail), "Inventory posting")
        definition, contracts = operation("inventory:movement_list", "GET")
        page, _ = RegisteredPage.objects.update_or_create(
            key=definition.key, defaults={"module": self.module, "label": definition.label, "is_active": True})
        for name in definition.routes:
            PageRoute.objects.update_or_create(route_name=name, slug="", defaults={"page": page})
        resource, _ = ModuleResource.objects.get_or_create(
            module=self.module, code=contracts[0].resource, defaults={"name": "Movements"})
        cap, _ = ResourceCapability.objects.update_or_create(
            resource=resource, action=CapabilityAction.objects.get(code="view"), defaults={"is_active": True})
        JobPositionPageAccess.objects.create(position=self.position, page=page, is_allowed=True)
        grant = JobPositionCapability.objects.create(position=self.position, capability=cap)
        self.assertContains(self.client.get(detail), "Review the stock movements")
        StockMovement.objects.create(warehouse=self.warehouse, variant=self.variant, quantity=-2,
                                     balance_after=1, movement_type="pos_sale", reference_type="sale",
                                     reference_id=str(self.sale.pk))
        self.assertContains(self.client.get(detail), "Posted quantities match")
        record = SaleReturn.objects.create(sale=self.sale, number="RET-BROKEN", created_by=self.staff, reason="Broken")
        SaleReturnItem.objects.create(sale_return=record, sale_item=self.item, quantity=1, condition="damaged",
                                      restocked_base_quantity=0, refund_amount="12.50", net_amount="12.50", tax_amount=0)
        url = reverse("sales:return_detail", args=[record.pk])
        self.assertContains(self.client.get(url), "No stock was returned")
        grant.delete()
        self.assertNotContains(self.client.get(url), "Inventory posting")
