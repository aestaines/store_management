from django import forms
from django.db.models import Q
from apps.core.forms import BootstrapFormMixin
from apps.stores.models import BusinessEntity, POSTerminal, RegulatoryApproval, Store
from .models import InvoiceSeries

class InvoiceSeriesForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = InvoiceSeries
        fields = ["business_entity","scope","store","terminal","regulatory_approval","document_type","prefix","suffix","number_start","number_end","effective_from","effective_until","warning_threshold_1","warning_threshold_2","warning_threshold_3","notes"]
        widgets = {"effective_from":forms.DateInput(attrs={"type":"date"}),"effective_until":forms.DateInput(attrs={"type":"date"}),"notes":forms.Textarea(attrs={"rows":3})}
    def __init__(self,*args,user,**kwargs):
        super().__init__(*args,**kwargs)
        store_id=getattr(user,"store_id",None)
        if store_id and not user.has_perm("accounts.manage_settings"):
            store=Store.objects.filter(pk=store_id).select_related("business_entity").first()
            entities=BusinessEntity.objects.filter(pk=store.business_entity_id) if store and store.business_entity_id else BusinessEntity.objects.none()
            stores=Store.objects.filter(pk=store_id); terminals=POSTerminal.objects.filter(store_id=store_id, is_active=True)
        else: entities,stores,terminals=BusinessEntity.objects.all(),Store.objects.all(),POSTerminal.objects.filter(is_active=True)
        self.fields["business_entity"].queryset=entities; self.fields["store"].queryset=stores
        selected_store_id = (
            self.data.get("store") if self.is_bound else
            getattr(self.instance, "store_id", None)
        )
        current_terminal_id = getattr(self.instance, "terminal_id", None)
        if selected_store_id:
            terminals = terminals.filter(store_id=selected_store_id)
            # Keep the already-assigned terminal visible on edit even if it has
            # since been deactivated. It is not exposed for a different branch.
            if current_terminal_id and str(selected_store_id) == str(getattr(self.instance, "store_id", "")):
                terminals = POSTerminal.objects.filter(
                    Q(store_id=selected_store_id, is_active=True)
                    | Q(pk=current_terminal_id, store_id=selected_store_id)
                )
        else:
            terminals = terminals.none()
        self.fields["terminal"].queryset = terminals
        self.fields["store"].label = "Store / Branch"
        self.fields["terminal"].label = "POS Terminal"
        self.fields["scope"].widget.attrs["data-invoice-series-scope"] = "true"
        self.fields["store"].widget.attrs["data-invoice-series-store"] = "true"
        self.fields["terminal"].widget.attrs["data-invoice-series-terminal"] = "true"
        self.fields["store"].help_text = "Required for Branch and POS Terminal scopes; not applicable to Taxpayer scope."
        self.fields["terminal"].help_text = "Required only for POS Terminal scope. Branch and Taxpayer scopes do not use a terminal."
        if not self.is_bound:
            self.initial["store"] = getattr(self.instance, "store_id", None)
            self.initial["terminal"] = current_terminal_id
        self.fields["store"].widget.attrs["data-terminal-options-url"] = "/sales/api/invoice-series/terminals/"
        if self.instance.pk:
            self.fields["store"].widget.attrs["data-series-id"] = str(self.instance.pk)
        approvals = RegulatoryApproval.objects.filter(
            business_entity__in=entities, status=RegulatoryApproval.Status.VERIFIED, is_active=True
        )
        if store_id and not user.has_perm("accounts.manage_settings"):
            approvals = approvals.filter(Q(scope=RegulatoryApproval.Scope.TAXPAYER) | Q(store_id=store_id))
        self.fields["regulatory_approval"].queryset = approvals.select_related("business_entity", "store", "terminal")
        self.fields["store"].required=False; self.fields["terminal"].required=False
        self.fields["effective_from"].required=False; self.fields["effective_until"].required=False
        self.fields["regulatory_approval"].help_text="Only verified and active approvals for the selected taxpayer are eligible."
        self.fields["number_start"].help_text="First number in the exact authorized range."
        self.fields["number_end"].help_text="Last number in the exact authorized range, inclusive."
        self.fields["prefix"].help_text="Optional display prefix, only when supported by the authorization."
        self.fields["suffix"].help_text="Optional display suffix, only when supported by the authorization."
        for field,label in [("warning_threshold_1","Warning 1 (% consumed)"),("warning_threshold_2","Warning 2 (% consumed)"),("warning_threshold_3","Warning 3 (% consumed)")]: self.fields[field].label=label
    def clean(self):
        c=super().clean(); entity=c.get("business_entity"); scope=c.get("scope"); store=c.get("store"); terminal=c.get("terminal"); approval=c.get("regulatory_approval")
        if scope==InvoiceSeries.Scope.TAXPAYER: c["store"]=None; c["terminal"]=None
        elif scope==InvoiceSeries.Scope.BRANCH:
            c["terminal"]=None
            if not store:self.add_error("store","Select the branch covered by this series.")
        elif scope==InvoiceSeries.Scope.TERMINAL:
            if not store:self.add_error("store","Select the terminal's branch.")
            if not terminal:self.add_error("terminal","Select the terminal covered by this series.")
            elif store and terminal.store_id!=store.pk:self.add_error("terminal","The terminal must belong to the selected branch.")
        if store and entity and store.business_entity_id!=entity.pk:self.add_error("store","The selected branch does not belong to this taxpayer.")
        if approval and entity and approval.business_entity_id!=entity.pk:self.add_error("regulatory_approval","The approval belongs to a different taxpayer.")
        if approval and scope:
            covers=approval.scope==RegulatoryApproval.Scope.TAXPAYER
            covers=covers or (approval.scope==RegulatoryApproval.Scope.BRANCH and store and approval.store_id==store.pk)
            covers=covers or (approval.scope==RegulatoryApproval.Scope.TERMINAL and scope==InvoiceSeries.Scope.TERMINAL and terminal and approval.terminal_id==terminal.pk)
            if not covers:self.add_error("regulatory_approval","The selected approval does not cover this series scope.")
        if self.instance.pk and self.instance.status!=InvoiceSeries.Status.DRAFT:self.add_error(None,"Only draft invoice series can be edited.")
        return c
