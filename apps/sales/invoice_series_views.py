from decimal import Decimal
from django.contrib import messages
from django.http import JsonResponse
from django.core.exceptions import PermissionDenied,ValidationError
from django.db.models import Q
from django.shortcuts import get_object_or_404,redirect,render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST
from apps.core.decorators import access_required
from apps.stores.models import Store,RegulatoryApproval
from .models import InvoiceSeries
from .invoice_status import DISPLAY_CHOICES, with_effective_status, blocking_reason
from .invoice_series_forms import InvoiceSeriesForm
from . import invoice_series_services

def _series_queryset_for(user):
    qs=InvoiceSeries.objects.select_related("business_entity","store","terminal","regulatory_approval","activated_by","replaces_series")
    sid=getattr(user,"store_id",None)
    if sid and not user.has_perm("accounts.manage_settings"):
        store=Store.objects.filter(pk=sid).select_related("business_entity").first()
        if not store:return qs.none()
        qs=qs.filter(Q(scope=InvoiceSeries.Scope.TAXPAYER,business_entity_id=store.business_entity_id)|Q(store_id=sid))
    return qs

def _metrics(obj):
    total=obj.number_end-obj.number_start+1; used=min(max(obj.next_number-obj.number_start,0),total); remaining=max(obj.number_end-obj.next_number+1,0)
    percent=Decimal(used)*Decimal("100")/Decimal(total) if total else Decimal("0")
    warning=next((n for n in (obj.warning_threshold_3,obj.warning_threshold_2,obj.warning_threshold_1) if percent>=n),None)
    return {"total_numbers":total,"consumed_numbers":used,"remaining_numbers":remaining,"consumed_percent":percent,"warning_threshold":warning}


@access_required("accounts.manage_invoice_series")
@require_GET
def invoice_series_terminal_options(request):
    store_id = request.GET.get("store_id", "").strip()
    if not store_id.isdigit():
        return JsonResponse({"results": []})
    stores = Store.objects.filter(pk=store_id)
    assigned_store_id = getattr(request.user, "store_id", None)
    if assigned_store_id and not request.user.has_perm("accounts.manage_settings"):
        stores = stores.filter(pk=assigned_store_id)

    # An inactive branch is only visible here when it is already assigned to
    # the draft being edited; it must never become a new assignment option.
    series_id = request.GET.get("series_id", "").strip()
    series = None
    if series_id.isdigit():
        series = _series_queryset_for(request.user).filter(pk=series_id, store_id=store_id).first()
    store = stores.first()
    if not store or (not store.is_active and not series):
        return JsonResponse({"results": []})

    terminals = store.terminals.filter(is_active=True)
    if series and series.terminal_id:
        terminals = (terminals | store.terminals.filter(pk=series.terminal_id))
    terminals = terminals.order_by("name", "code")
    return JsonResponse({
        "results": [
            {"id": terminal.pk, "label": f"{terminal.code} — {terminal.name}"}
            for terminal in terminals
        ]
    })

@access_required("accounts.manage_invoice_series")
def invoice_series_list(request):
    qs=with_effective_status(_series_queryset_for(request.user)); status=request.GET.get("status","").strip(); scope=request.GET.get("scope","").strip()
    if status in dict(DISPLAY_CHOICES):qs=qs.filter(effective_status=status)
    if scope in InvoiceSeries.Scope.values:qs=qs.filter(scope=scope)
    return render(request,"sales/invoice_series_list.html",{"series_rows":[(x,_metrics(x)) for x in qs],"selected_status":status,"selected_scope":scope,"status_choices":DISPLAY_CHOICES})

@access_required("accounts.manage_invoice_series")
def invoice_series_detail(request,pk):
    obj=get_object_or_404(with_effective_status(_series_queryset_for(request.user)),pk=pk)
    return render(request,"sales/invoice_series_detail.html",{"series":obj,"metrics":_metrics(obj),"blocking_reason":blocking_reason(obj) if obj.status == "active" else ""})

@access_required("accounts.manage_invoice_series")
def invoice_series_create(request):
    form=InvoiceSeriesForm(request.POST or None,user=request.user)
    if request.method=="POST" and form.is_valid():
        data={k:form.cleaned_data[k] for k in InvoiceSeriesForm.Meta.fields}; data["next_number"]=data["number_start"]
        try:obj=invoice_series_services.create_invoice_series(user=request.user,data=data,request=request)
        except (ValidationError,PermissionDenied) as exc:form.add_error(None,exc)
        else:
            messages.success(request,"Invoice series saved as Draft. No invoice numbers have been allocated.")
            return redirect("sales:invoice_series_detail",pk=obj.pk)
    return render(request,"form_page.html",{"form":form,"title":"Create invoice series","subtitle":"Enter the authorized range exactly as documented. Saving creates a draft only; no invoice numbers are allocated.","back_url":reverse("sales:invoice_series_list"),"submit_label":"Save as draft"})

@access_required("accounts.manage_invoice_series")
def invoice_series_edit(request,pk):
    obj=get_object_or_404(_series_queryset_for(request.user),pk=pk); form=InvoiceSeriesForm(request.POST or None,instance=obj,user=request.user)
    if request.method=="POST" and form.is_valid():
        data={k:form.cleaned_data[k] for k in InvoiceSeriesForm.Meta.fields}; data["next_number"]=obj.number_start
        try:invoice_series_services.update_invoice_series(series_id=obj.pk,user=request.user,changes=data,request=request)
        except (ValidationError,PermissionDenied) as exc:form.add_error(None,exc)
        else:
            messages.success(request,"Draft invoice series updated.")
            return redirect("sales:invoice_series_detail",pk=obj.pk)
    return render(request,"form_page.html",{"form":form,"title":f"Edit invoice series #{obj.pk}","subtitle":"Only draft series can be edited. Established series must be suspended/closed and replaced.","back_url":reverse("sales:invoice_series_detail",args=[obj.pk]),"submit_label":"Save draft changes"})

@access_required("accounts.manage_invoice_series")
@require_POST
def invoice_series_action(request,pk,action):
    obj=get_object_or_404(_series_queryset_for(request.user),pk=pk); reason=request.POST.get("reason","").strip()
    try:
        if action=="activate":invoice_series_services.activate_invoice_series(series_id=pk,user=request.user,request=request); message="Invoice series activated. Official invoice allocation remains disabled."
        elif action=="suspend":invoice_series_services.suspend_invoice_series(series_id=pk,user=request.user,reason=reason,request=request); message="Invoice series suspended."
        elif action=="close":invoice_series_services.close_invoice_series(series_id=pk,user=request.user,reason=reason,request=request); message="Invoice series closed."
        else:
            from django.http import Http404
            raise Http404
    except PermissionDenied:raise
    except ValidationError as exc:messages.error(request,"; ".join(exc.messages))
    else:messages.success(request,message)
    return redirect("sales:invoice_series_detail",pk=obj.pk)

@access_required("accounts.manage_invoice_series")
def invoice_series_replacement(request,pk):
    from django import forms
    from apps.core.forms import BootstrapFormMixin
    prior=get_object_or_404(_series_queryset_for(request.user),pk=pk)
    if prior.status not in {InvoiceSeries.Status.ACTIVE,InvoiceSeries.Status.SUSPENDED,InvoiceSeries.Status.EXHAUSTED,InvoiceSeries.Status.CLOSED}:
        messages.error(request,"A replacement can only be created for an established series."); return redirect("sales:invoice_series_detail",pk=pk)
    class ReplacementForm(BootstrapFormMixin,forms.Form):
        regulatory_approval=forms.ModelChoiceField(queryset=RegulatoryApproval.objects.none())
        number_start=forms.IntegerField(min_value=1); number_end=forms.IntegerField(min_value=1)
        effective_from=forms.DateField(required=False,widget=forms.DateInput(attrs={"type":"date"}))
        effective_until=forms.DateField(required=False,widget=forms.DateInput(attrs={"type":"date"}))
        notes=forms.CharField(required=False,max_length=1000,widget=forms.Textarea(attrs={"rows":3}))
        def clean(self):
            c=super().clean()
            if c.get("number_start") and c.get("number_end") and c["number_end"]<c["number_start"]:self.add_error("number_end","Ending number must not be lower than starting number.")
            return c
    form=ReplacementForm(request.POST or None)
    approvals = RegulatoryApproval.objects.filter(
        business_entity_id=prior.business_entity_id,
        status=RegulatoryApproval.Status.VERIFIED,
        is_active=True,
    )
    if prior.scope == InvoiceSeries.Scope.TAXPAYER:
        approvals = approvals.filter(scope=RegulatoryApproval.Scope.TAXPAYER)
    elif prior.scope == InvoiceSeries.Scope.BRANCH:
        approvals = approvals.filter(
            Q(scope=RegulatoryApproval.Scope.TAXPAYER)
            | Q(scope=RegulatoryApproval.Scope.BRANCH, store_id=prior.store_id)
        )
    else:
        approvals = approvals.filter(
            Q(scope=RegulatoryApproval.Scope.TAXPAYER)
            | Q(scope=RegulatoryApproval.Scope.BRANCH, store_id=prior.store_id)
            | Q(scope=RegulatoryApproval.Scope.TERMINAL, terminal_id=prior.terminal_id)
        )
    form.fields["regulatory_approval"].queryset=approvals
    if request.method=="POST" and form.is_valid():
        try:new=invoice_series_services.create_replacement_invoice_series(prior_series_id=pk,user=request.user,data=form.cleaned_data,request=request)
        except (ValidationError,PermissionDenied) as exc:form.add_error(None,exc)
        else:
            messages.success(request,"Replacement series created as Draft and linked to the prior series.")
            return redirect("sales:invoice_series_detail",pk=new.pk)
    return render(request,"form_page.html",{"form":form,"title":f"Renew invoice series #{pk}","subtitle":"Enter the new authorized range and verified supporting approval. The replacement remains Draft.","back_url":reverse("sales:invoice_series_detail",args=[pk]),"submit_label":"Create replacement draft"})
