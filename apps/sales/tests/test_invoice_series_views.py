from django.contrib.auth.models import Permission
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from apps.core.testing import RoleTestCase
from apps.sales.models import InvoiceSeries
from apps.stores.models import BusinessEntity,POSTerminal,RegulatoryApproval,Store

class InvoiceSeriesViewTests(RoleTestCase):
    def setUp(self):
        self.entity=BusinessEntity.objects.create(code="SER-VIEW",registered_name="Series View Taxpayer",tin="123456789")
        self.branch=Store.objects.create(name="Series Branch",code="SER-BR",business_entity=self.entity)
        self.other_entity=BusinessEntity.objects.create(code="SER-OTHER",registered_name="Other Taxpayer")
        self.other_branch=Store.objects.create(name="Other Series Branch",code="SER-OBR",business_entity=self.other_entity)
        self.approval=RegulatoryApproval.objects.create(business_entity=self.entity,scope=RegulatoryApproval.Scope.TAXPAYER,approval_type="sample_authorization",reference_number="SER-AUTH",document_reference="private://series/approval",status=RegulatoryApproval.Status.VERIFIED,is_active=True,verified_at=timezone.now(),verified_by=self.owner)
        self.client=Client()
    def make_series(self,entity=None,store=None):
        entity=entity or self.entity
        approval=self.approval if entity==self.entity else RegulatoryApproval.objects.create(business_entity=entity,scope=RegulatoryApproval.Scope.TAXPAYER,approval_type="sample_authorization",reference_number="OTHER-AUTH",document_reference="private://series/other",status=RegulatoryApproval.Status.VERIFIED,is_active=True,verified_at=timezone.now(),verified_by=self.owner)
        return InvoiceSeries.objects.create(business_entity=entity,scope=InvoiceSeries.Scope.BRANCH if store else InvoiceSeries.Scope.TAXPAYER,store=store,regulatory_approval=approval,document_type="sales_invoice",number_start=100,number_end=199,next_number=100)
    def test_invoice_series_close_form_renders_csrf_token(self):
        series = self.make_series(store=self.branch)
        series.status = InvoiceSeries.Status.ACTIVE
        series.save(update_fields=["status"])
        self.client.force_login(self.owner)

        response = self.client.get(
            reverse("sales:invoice_series_detail", args=[series.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="csrfmiddlewaretoken"')
        self.assertNotContains(response, 'value="NOTPROVIDED"')

    def test_owner_can_open_list_and_create_draft(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse("sales:invoice_series_list")).status_code,200)
        response=self.client.post(reverse("sales:invoice_series_create"),{"business_entity":self.entity.pk,"scope":"taxpayer","regulatory_approval":self.approval.pk,"document_type":"sales_invoice","prefix":"","suffix":"","number_start":"200","number_end":"299","effective_from":"","effective_until":"","warning_threshold_1":"70","warning_threshold_2":"85","warning_threshold_3":"95","notes":""})
        self.assertEqual(response.status_code,302)
        self.assertTrue(InvoiceSeries.objects.filter(number_start=200,status="draft").exists())
    def test_user_without_permission_is_forbidden(self):
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(reverse("sales:invoice_series_list")).status_code,403)
    def test_branch_user_sees_taxpayer_and_own_branch_only(self):
        taxpayer,branch=self.make_series(),self.make_series(store=self.branch); other=self.make_series(self.other_entity,self.other_branch)
        perm=Permission.objects.get(content_type__app_label="accounts",codename="manage_invoice_series")
        self.manager.user_permissions.add(perm); self.manager.store=self.branch; self.manager.save(update_fields=["store"]); self.client.force_login(self.manager)
        response=self.client.get(reverse("sales:invoice_series_list")); self.assertEqual(response.status_code,200)
        ids={obj.pk for obj,metrics in response.context["series_rows"]}
        self.assertEqual(ids,{taxpayer.pk,branch.pk}); self.assertNotIn(other.pk,ids)
    def test_cross_branch_detail_is_hidden(self):
        other=self.make_series(self.other_entity,self.other_branch); perm=Permission.objects.get(content_type__app_label="accounts",codename="manage_invoice_series")
        self.manager.user_permissions.add(perm); self.manager.store=self.branch; self.manager.save(update_fields=["store"]); self.client.force_login(self.manager)
        self.assertEqual(self.client.get(reverse("sales:invoice_series_detail",args=[other.pk])).status_code,404)

    def test_edit_draft_prefills_saved_store_and_terminal(self):
        terminal = POSTerminal.objects.create(
            store=self.branch, code="SER-EDIT-01", name="Saved Edit Terminal"
        )
        series = InvoiceSeries.objects.create(
            business_entity=self.entity,
            scope=InvoiceSeries.Scope.TERMINAL,
            store=self.branch,
            terminal=terminal,
            regulatory_approval=self.approval,
            document_type="sales_invoice",
            number_start=300,
            number_end=399,
            next_number=300,
        )
        self.client.force_login(self.owner)
        response = self.client.get(reverse("sales:invoice_series_edit", args=[series.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["form"]["store"].value(), self.branch.pk)
        self.assertEqual(response.context["form"]["terminal"].value(), terminal.pk)

    def test_edit_branch_scope_shows_saved_store_and_disables_terminal_in_ui(self):
        series = self.make_series(store=self.branch)
        self.client.force_login(self.owner)
        response = self.client.get(reverse("sales:invoice_series_edit", args=[series.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["form"]["scope"].value(), InvoiceSeries.Scope.BRANCH)
        self.assertEqual(response.context["form"]["store"].value(), self.branch.pk)
        self.assertIsNone(response.context["form"]["terminal"].value())
        self.assertContains(response, f'<option value="{self.branch.pk}" selected')
        self.assertContains(response, "Not applicable for this scope")
        self.assertContains(response, "Required only for POS Terminal scope")

    def test_edit_taxpayer_scope_has_no_store_or_terminal_selection(self):
        series = self.make_series()
        self.client.force_login(self.owner)
        response = self.client.get(reverse("sales:invoice_series_edit", args=[series.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["form"]["scope"].value(), InvoiceSeries.Scope.TAXPAYER)
        self.assertIsNone(response.context["form"]["store"].value())
        self.assertIsNone(response.context["form"]["terminal"].value())
        self.assertContains(response, "not applicable to Taxpayer scope")

    def test_edit_draft_keeps_its_existing_inactive_terminal_selected(self):
        terminal = POSTerminal.objects.create(
            store=self.branch, code="SER-EDIT-02", name="Inactive Saved Terminal",
            is_active=False,
        )
        series = InvoiceSeries.objects.create(
            business_entity=self.entity,
            scope=InvoiceSeries.Scope.TERMINAL,
            store=self.branch,
            terminal=terminal,
            regulatory_approval=self.approval,
            document_type="sales_invoice",
            number_start=400,
            number_end=499,
            next_number=400,
        )
        self.client.force_login(self.owner)
        response = self.client.get(reverse("sales:invoice_series_edit", args=[series.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["form"]["store"].value(), self.branch.pk)
        self.assertEqual(response.context["form"]["terminal"].value(), terminal.pk)
        options = self.client.get(
            reverse("sales:api_invoice_series_terminal_options"),
            {"store_id": self.branch.pk, "series_id": series.pk},
        ).json()["results"]
        self.assertIn(terminal.pk, {item["id"] for item in options})

    def test_invoice_series_terminal_options_are_limited_to_selected_branch(self):
        own_terminal = POSTerminal.objects.create(
            store=self.branch, code="SER-T1", name="Series Terminal 1"
        )
        other_terminal = POSTerminal.objects.create(
            store=self.other_branch, code="SER-T2", name="Other Branch Terminal"
        )
        self.client.force_login(self.owner)
        response = self.client.get(
            reverse("sales:api_invoice_series_terminal_options"),
            {"store_id": self.branch.pk},
        )
        self.assertEqual(response.status_code, 200)
        terminal_ids = {item["id"] for item in response.json()["results"]}
        self.assertEqual(terminal_ids, {own_terminal.pk})
        self.assertNotIn(other_terminal.pk, terminal_ids)

    def test_branch_user_cannot_load_another_branches_terminals(self):
        POSTerminal.objects.create(
            store=self.other_branch, code="SER-T3", name="Other Branch Terminal"
        )
        permission = Permission.objects.get(
            content_type__app_label="accounts",
            codename="manage_invoice_series",
        )
        self.manager.user_permissions.add(permission)
        self.manager.store = self.branch
        self.manager.save(update_fields=["store"])
        self.client.force_login(self.manager)
        response = self.client.get(
            reverse("sales:api_invoice_series_terminal_options"),
            {"store_id": self.other_branch.pk},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["results"], [])
