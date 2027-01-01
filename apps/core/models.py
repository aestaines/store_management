from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class RegisteredModule(models.Model):
    """Deployment metadata only. Never use presence here as an access grant."""

    key = models.CharField(max_length=100, primary_key=True)
    plugin = models.CharField(max_length=80)
    definition = models.JSONField()
    available = models.BooleanField(default=False)
    enabled = models.BooleanField(default=True)
    sidebar_group = models.CharField(max_length=50, blank=True)
    label_override = models.CharField(max_length=120, blank=True)
    sort_order = models.PositiveIntegerField(default=0)
    visible = models.BooleanField(default=False)

    class Meta:
        default_permissions = ()


class SubscriptionPlan(models.Model):
    """One revision. Publish a new revision to change the module set."""

    code = models.SlugField(max_length=50)
    display_name = models.CharField(max_length=120, blank=True, default="")
    description = models.TextField(max_length=1000, blank=True, default="")
    display_order = models.PositiveIntegerField(default=0)
    marketing_label = models.CharField(max_length=60, blank=True, default="")
    is_featured = models.BooleanField(default=False)
    is_public = models.BooleanField(default=False)

    @property
    def public_name(self):
        return self.display_name or " ".join(
            word.upper() if word.lower() in {"pos", "erp", "hris"} else word.capitalize()
            for word in self.code.replace("-", " ").replace("_", " ").split()
        )
    version = models.PositiveIntegerField()
    price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    cycle = models.CharField(max_length=8, blank=True, choices=[("monthly", "Monthly"), ("annual", "Annual")])

    @property
    def terms(self):
        return f"₱{self.price:,.2f} · {self.get_cycle_display()}" if self.price else "Unpriced"

    modules = models.ManyToManyField(RegisteredModule, related_name="plans")
    is_active = models.BooleanField(default=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["code", "version"], name="core_unique_plan_revision"),
            models.CheckConstraint(
                condition=(models.Q(price__isnull=True, cycle="") |
                           models.Q(price__isnull=False, price__gt=0, cycle__in=["monthly", "annual"])),
                name="core_plan_price_cycle",
            ),
            models.CheckConstraint(condition=models.Q(version__gte=1), name="core_plan_version_positive"),
        ]


class BusinessSubscription(models.Model):
    business = models.OneToOneField("stores.BusinessEntity", on_delete=models.PROTECT)
    plan = models.ForeignKey(SubscriptionPlan, on_delete=models.PROTECT)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    initial_payment_pending = models.BooleanField(default=False)
    suspended_modules = models.ManyToManyField(RegisteredModule, blank=True, related_name="+")
    compatibility = models.BooleanField(default=False)
    closure = models.CharField(max_length=10, blank=True, default="",
                               choices=[("cancelled", "Cancelled"), ("terminated", "Terminated")])

    class Meta:
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=models.Q(ends_at__isnull=True) | models.Q(ends_at__gt=models.F("starts_at")),
                name="core_valid_subscription_dates",
            ),
            models.CheckConstraint(
                condition=models.Q(closure="") | models.Q(is_active=False, closure__in=["cancelled", "terminated"]),
                name="core_closed_subscription_inactive",
            ),
            models.CheckConstraint(
                condition=models.Q(initial_payment_pending=False) | models.Q(is_active=False, closure="", ends_at__isnull=True),
                name="core_initial_subscription_inactive",
            ),
        ]


class BusinessRole(TimeStampedModel):
    recommended_for = models.ManyToManyField("organization.JobPosition", blank=True, related_name="recommended_roles")
    business = models.ForeignKey("stores.BusinessEntity", on_delete=models.PROTECT)
    name = models.CharField(max_length=100)
    actions = models.JSONField(default=list)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["business", "name"], name="core_role_name_per_business"),
        ]


class BranchRoleAssignment(TimeStampedModel):
    approval = models.JSONField(default=dict, blank=True)
    role = models.ForeignKey(BusinessRole, on_delete=models.PROTECT)
    member = models.ForeignKey("accounts.BusinessEntityStaffMembership", on_delete=models.PROTECT)
    branch = models.ForeignKey("stores.Store", on_delete=models.PROTECT)
    is_active = models.BooleanField(default=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["member", "branch", "role"], name="core_member_branch_role"),
        ]


class BillingStatement(TimeStampedModel):
    initial_payment = models.BooleanField(default=False)
    upgrade = models.OneToOneField("PlanChangeRequest", null=True, blank=True,
                                   on_delete=models.PROTECT, related_name="adjustment")
    calculation = models.JSONField(default=dict, blank=True)
    subscription = models.ForeignKey(BusinessSubscription, on_delete=models.PROTECT)
    plan = models.ForeignKey(SubscriptionPlan, on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    cycle = models.CharField(max_length=8)
    due = models.DateField()
    instructions = models.TextField()
    previous_end = models.DateTimeField()
    renewed_until = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=8, default="open", choices=[
        ("open", "Awaiting payment"), ("review", "Under review"), ("paid", "Paid"), ("void", "Cancelled"),
    ])

    class Meta:
        default_permissions = ()
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="core_positive_bill"),
            models.CheckConstraint(condition=models.Q(initial_payment=False) | models.Q(upgrade__isnull=True),
                                   name="core_initial_bill_not_upgrade"),
        ]


class SubscriptionPayment(TimeStampedModel):
    statement = models.ForeignKey(BillingStatement, on_delete=models.PROTECT, related_name="payments")
    method = models.CharField(max_length=10, choices=[
        ("gcash", "GCash"), ("maya", "Maya"), ("bank", "Bank transfer"), ("cash", "Cash"),
    ])
    reference = models.CharField(max_length=80)
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    proof = models.BinaryField(null=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True)
    reviewed_at = models.DateTimeField(null=True)
    rejection = models.CharField(max_length=250, blank=True)
    # Only verified payments reserve a reference. Rejected submissions can be corrected.
    verified_key = models.CharField(max_length=92, unique=True, null=True)

    class Meta:
        default_permissions = ()


class PaymentAttachment(TimeStampedModel):
    """Private supporting evidence retained with the verified subscription payment."""
    payment = models.ForeignKey(SubscriptionPayment, related_name="attachments", on_delete=models.PROTECT)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="+", on_delete=models.PROTECT)
    filename = models.CharField(max_length=180)
    media_type = models.CharField(max_length=100)
    content = models.BinaryField()

    class Meta:
        default_permissions = ()


class BillingNotice(TimeStampedModel):
    """Shared inbox. Retain the original table and statement references."""
    business = models.ForeignKey("stores.BusinessEntity", null=True, on_delete=models.CASCADE)
    module = models.CharField(max_length=32, default="billing")
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    statement = models.ForeignKey(BillingStatement, null=True, on_delete=models.CASCADE)
    platform = models.BooleanField(default=False)
    title = models.CharField(max_length=100)
    message = models.CharField(max_length=500)
    read_at = models.DateTimeField(null=True)

    class Meta:
        default_permissions = ()
        indexes = [models.Index(fields=["recipient", "read_at"])]


class RegistrationRequest(TimeStampedModel):
    application = models.ForeignKey("MarketApplication", null=True, on_delete=models.PROTECT, related_name="inquiries")
    requested_release = models.CharField(max_length=12, blank=True)
    business = models.CharField(max_length=150)
    contact = models.CharField(max_length=100)
    email = models.EmailField()
    branches = models.PositiveIntegerField()
    requested_terms = models.CharField(max_length=180, blank=True)
    status = models.CharField(max_length=12, default="new", choices=[
        ("new", "New"), ("contacted", "Contacted"), ("closed", "Closed"),
    ])

    class Meta:
        default_permissions = ()
        indexes = [models.Index(fields=["status", "created_at"])]


class MarketApplication(TimeStampedModel):
    """Public product copy only. Never used to grant operational access."""
    CATEGORIES = [
        ("retail", "Retail & sales"), ("supply", "Inventory & purchasing"),
        ("people", "Human resources"), ("finance", "Finance & accounting"),
        ("commerce", "Commerce & delivery"), ("operations", "Business operations"),
    ]
    RELEASES = [("available", "Available"), ("beta", "Beta"), ("soon", "Coming soon"), ("planned", "Planned")]
    ICONS = [(key, key.title()) for key in (
        "checkout", "box", "people", "clock", "wallet", "truck", "chart", "calendar", "document", "shop",
    )]
    slug = models.SlugField(unique=True, help_text="Permanent public URL identifier.")
    name = models.CharField(max_length=80)
    category = models.CharField(max_length=16, choices=CATEGORIES)
    icon = models.CharField(max_length=12, choices=ICONS)
    summary = models.CharField(max_length=180)
    features = models.TextField(max_length=1500, help_text="Enter one feature per line.")
    release = models.CharField(max_length=12, choices=RELEASES, default="planned")
    position = models.PositiveIntegerField(default=100, verbose_name="Display order")
    featured = models.BooleanField(default=False, help_text="Show in the first six featured slots on the homepage.")
    visible = models.BooleanField(default=False, verbose_name="Publish on website")

    @property
    def action(self):
        return {"available": "Request subscription", "beta": "Request early access",
                "soon": "Join waitlist", "planned": "Express interest"}[self.release]

    class Meta:
        ordering = ["position", "name", "pk"]
        default_permissions = ()


class InternalMail(TimeStampedModel):
    business = models.ForeignKey("stores.BusinessEntity", null=True, on_delete=models.PROTECT)
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    audience = models.CharField(max_length=16, default="selected")
    recipients = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="+")
    cc = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="+", blank=True)
    bcc = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="+", blank=True)
    rich_body = models.TextField(blank=True)
    subject = models.CharField(max_length=180, blank=True)
    body = models.TextField(blank=True)
    style = models.CharField(max_length=16, default="letter")
    folder = models.CharField(max_length=12, default="drafts")
    sent_at = models.DateTimeField(null=True)

    class Meta:
        default_permissions = ()
        indexes = [models.Index(fields=["sender", "business", "folder"])]


class MailDelivery(models.Model):
    mail = models.ForeignKey(InternalMail, on_delete=models.CASCADE, related_name="deliveries")
    business = models.ForeignKey("stores.BusinessEntity", on_delete=models.PROTECT)
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    read_at = models.DateTimeField(null=True)

    class Meta:
        default_permissions = ()
        constraints = [models.UniqueConstraint(fields=["mail", "business", "recipient"], name="unique_internal_delivery")]
        indexes = [models.Index(fields=["recipient", "business", "read_at"])]


class Conversation(TimeStampedModel):
    business = models.ForeignKey("stores.BusinessEntity", on_delete=models.PROTECT)
    title = models.CharField(max_length=120, blank=True)
    direct_pair = models.CharField(max_length=48, null=True)
    members = models.ManyToManyField(settings.AUTH_USER_MODEL, through="ChatParticipant")

    class Meta:
        default_permissions = ()
        constraints = [models.UniqueConstraint(fields=["business", "direct_pair"], name="unique_business_pair")]


class ChatParticipant(models.Model):
    room = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="participants")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    last_seen = models.PositiveBigIntegerField(default=0)

    class Meta:
        default_permissions = ()
        constraints = [models.UniqueConstraint(fields=["room", "user"], name="unique_room_member")]


class ChatPost(models.Model):
    room = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="posts")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        indexes = [models.Index(fields=["room", "id"])]


class ChatAttachment(models.Model):
    post = models.ForeignKey(ChatPost, on_delete=models.CASCADE, related_name="attachments")
    storage_key = models.CharField(max_length=100, unique=True)
    filename = models.CharField(max_length=200)
    media_type = models.CharField(max_length=100)
    size = models.PositiveIntegerField()

    class Meta:
        default_permissions = ()
        ordering = ["pk"]

    @property
    def kind(self):
        return self.media_type.split("/")[0]


class ChatReaction(models.Model):
    post = models.ForeignKey(ChatPost, on_delete=models.CASCADE, related_name="reactions")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    emoji = models.CharField(max_length=16)

    class Meta:
        default_permissions = ()
        constraints = [models.UniqueConstraint(fields=["post", "user"], name="one_chat_reaction_per_person")]


class MailAttachment(models.Model):
    mail = models.ForeignKey(InternalMail, on_delete=models.CASCADE, related_name="attachments")
    storage_key = models.CharField(max_length=100, unique=True)
    filename = models.CharField(max_length=200)
    media_type = models.CharField(max_length=100)
    size = models.PositiveIntegerField()

    class Meta:
        default_permissions = ()
        ordering = ["pk"]


class CashierApproval(TimeStampedModel):
    """Owner-confirmed access for a single primary assignment and appointment."""
    member = models.OneToOneField("accounts.BusinessEntityStaffMembership", on_delete=models.CASCADE)
    snapshot = models.JSONField(default=dict)

    class Meta:
        default_permissions = ()


class MenuItem(TimeStampedModel):
    """Platform navigation metadata. Authorization is evaluated separately."""

    class Kind(models.TextChoices):
        GROUP = "group", "Group"
        PAGE = "page", "Page"

    code = models.SlugField(max_length=120, unique=True)
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="children",
    )
    module = models.ForeignKey(
        RegisteredModule, null=True, blank=True, on_delete=models.PROTECT, related_name="menu_items",
    )
    menu_type = models.CharField(max_length=8, choices=Kind.choices)
    route_name = models.CharField(max_length=150, blank=True)
    icon = models.CharField(max_length=80, blank=True)
    search_keywords = models.CharField(max_length=255, blank=True)
    sort_order = models.PositiveIntegerField(default=0)
    is_visible = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        default_permissions = ()
        ordering = ("sort_order", "code")
        indexes = [models.Index(fields=["parent", "sort_order"], name="core_menu_parent_order")]
        constraints = [
            models.CheckConstraint(
                condition=(models.Q(menu_type="group", route_name="")
                           | (models.Q(menu_type="page") & ~models.Q(route_name=""))),
                name="core_menu_route_by_type",
            ),
        ]

    def __str__(self):
        return self.name

    def clean(self):
        from .navigation import NAVIGATION

        super().clean()
        if self.menu_type == self.Kind.PAGE:
            routes = {item["url"] for group in NAVIGATION for item in group.get("items", [group])}
            if self.route_name not in routes:
                raise ValidationError({"route_name": "Choose a registered navigation destination."})
            if self.pk and self.children.exists():
                raise ValidationError({"menu_type": "Move all children before converting a group to a page."})
        elif self.route_name:
            raise ValidationError({"route_name": "Groups cannot open a page."})

        seen = {self.pk}
        ancestor = self.parent_id
        while ancestor is not None:
            if ancestor in seen:
                raise ValidationError({"parent": "Menu groups cannot form a cycle."})
            seen.add(ancestor)
            row = MenuItem.objects.filter(pk=ancestor).values("parent_id", "menu_type").first()
            if not row or row["menu_type"] != self.Kind.GROUP:
                raise ValidationError({"parent": "Choose an existing menu group."})
            ancestor = row["parent_id"]

    def save(self, *args, **kwargs):
        from django.db import transaction

        with transaction.atomic():
            # Serialize hierarchy changes, including concurrent moves of sibling groups.
            if self.pk or self.parent_id:
                list(MenuItem.objects.select_for_update().order_by("pk").values_list("pk", flat=True))
            self.full_clean()
            return super().save(*args, **kwargs)


class ModuleResource(TimeStampedModel):
    """A stable resource within a registered module, independent of menu placement."""

    module = models.ForeignKey(RegisteredModule, on_delete=models.PROTECT, related_name="resources")
    code = models.CharField(
        max_length=80,
        validators=[RegexValidator(r"\A[a-z][a-z0-9_]*\Z", "Use a lowercase resource identifier.")],
    )
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        default_permissions = ()
        ordering = ("module_id", "sort_order", "code")
        constraints = [
            models.UniqueConstraint(fields=["module", "code"], name="core_module_resource_code"),
            models.CheckConstraint(condition=~models.Q(code=""), name="core_resource_code_nonempty"),
        ]

    def __str__(self):
        return f"{self.module_id}.{self.code}"

    def clean(self):
        super().clean()
        if self.pk is not None:
            identity = type(self).objects.filter(pk=self.pk).values_list("module_id", "code").first()
            if identity is not None and identity != (self.module_id, self.code):
                raise ValidationError("The module and resource code cannot be changed after registration.")

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class CapabilityAction(TimeStampedModel):
    """One reusable action name. Resource support and user grants are separate."""

    code = models.CharField(
        max_length=80, unique=True,
        validators=[RegexValidator(
            r"\A[a-z][a-z0-9_]*\Z",
            "Start with a lowercase letter and use lowercase letters, digits or underscores.",
        )],
    )
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        default_permissions = ()
        ordering = ("sort_order", "code")
        constraints = [
            models.CheckConstraint(condition=~models.Q(code=""), name="core_action_code_nonempty"),
        ]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        if self.pk is not None:
            original = type(self).objects.filter(pk=self.pk).values_list("code", flat=True).first()
            if original is not None and original != self.code:
                raise ValidationError({"code": "Registered action codes cannot be changed."})

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

class ResourceCapability(TimeStampedModel):
    """Supported resource action, not an authorization grant."""

    resource = models.ForeignKey(ModuleResource, on_delete=models.PROTECT, related_name="capabilities")
    action = models.ForeignKey(CapabilityAction, on_delete=models.PROTECT, related_name="resource_capabilities")
    is_active = models.BooleanField(default=True)

    class Meta:
        default_permissions = ()
        ordering = ("resource_id", "action_id")
        constraints = [
            models.UniqueConstraint(fields=["resource", "action"], name="core_resource_action_unique"),
        ]

    def __str__(self):
        return f"{self.resource}.{self.action.code}"

    def clean(self):
        super().clean()
        if self.pk is not None:
            identity = type(self).objects.filter(pk=self.pk).values_list("resource_id", "action_id").first()
            if identity is not None and identity != (self.resource_id, self.action_id):
                raise ValidationError("Registered resource and action cannot be changed.")

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class RegisteredPage(TimeStampedModel):
    """Deployment metadata; registration never grants access."""

    key = models.CharField(max_length=120, primary_key=True)
    module = models.ForeignKey(RegisteredModule, on_delete=models.PROTECT, related_name="pages")
    label = models.CharField(max_length=120)
    is_active = models.BooleanField(default=False)

    class Meta:
        default_permissions = ()
        ordering = ("key",)


class PageRoute(models.Model):
    """Exact route selector; empty slug denotes a non-dispatched route."""

    page = models.ForeignKey(RegisteredPage, on_delete=models.PROTECT, related_name="routes")
    route_name = models.CharField(max_length=150)
    slug = models.CharField(max_length=100, blank=True, default="")

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["route_name", "slug"], name="core_page_route_selector"),
            models.CheckConstraint(condition=~models.Q(route_name=""), name="core_page_route_nonempty"),
        ]


class AdministratorPageGrant(models.Model):
    """Explicit page authority for one delegated business membership."""

    membership = models.ForeignKey(
        "accounts.BusinessEntityMembership", on_delete=models.CASCADE,
        related_name="page_grants",
    )
    page = models.ForeignKey(RegisteredPage, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["membership", "page"], name="core_admin_page_unique",
            ),
        ]


class AdministratorCapabilityGrant(TimeStampedModel):
    """Explicit granular action grant for one business administrator.

    Storage alone does not authorize an operation.
    Runtime authorization must validate membership, scope,
    delegation policy, subscription and capability eligibility.
    """

    membership = models.ForeignKey(
        "accounts.BusinessEntityMembership",
        on_delete=models.CASCADE,
        related_name="capability_grants",
    )

    capability = models.ForeignKey(
        ResourceCapability,
        on_delete=models.PROTECT,
        related_name="administrator_grants",
    )

    class Meta:
        default_permissions = ()
        ordering = ("membership_id", "capability_id")
        constraints = [
            models.UniqueConstraint(
                fields=["membership", "capability"],
                name="core_admin_capability_unique",
            ),
        ]

    def clean(self):
        super().clean()

        if self.pk is not None:
            identity = type(self).objects.filter(
                pk=self.pk,
            ).values_list(
                "membership_id",
                "capability_id",
            ).first()

            if identity is not None and identity != (
                self.membership_id,
                self.capability_id,
            ):
                raise ValidationError(
                    "Membership and capability cannot be changed."
                )

        if self.membership_id is not None:
            from apps.accounts.models import BusinessEntityMembership

            if not BusinessEntityMembership.objects.filter(
                pk=self.membership_id,
                role=BusinessEntityMembership.Role.ADMINISTRATOR,
            ).exists():
                raise ValidationError({
                    "membership": (
                        "Only business administrator memberships "
                        "can receive administrator capability grants."
                    ),
                })

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class PlanChangeRequest(TimeStampedModel):
    subscription = models.ForeignKey(BusinessSubscription, on_delete=models.PROTECT)
    target = models.ForeignKey(SubscriptionPlan, on_delete=models.PROTECT)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    proposal = models.JSONField()
    status = models.CharField(max_length=16, default="pending")
    reason = models.CharField(max_length=500, blank=True)

    class Meta:
        default_permissions = ()
