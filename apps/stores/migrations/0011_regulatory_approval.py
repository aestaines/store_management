# Generated for taxpayer-, branch- and terminal-scoped regulatory approvals.
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("stores", "0010_registration_verification"),
    ]

    operations = [
        migrations.CreateModel(
            name="RegulatoryApproval",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("scope", models.CharField(choices=[("taxpayer", "Taxpayer"), ("branch", "Branch"), ("terminal", "POS terminal")], default="taxpayer", max_length=12)),
                ("approval_type", models.CharField(help_text="Authorization type/code exactly applicable to this taxpayer and deployment; do not assume a universal type.", max_length=60)),
                ("reference_number", models.CharField(blank=True, max_length=100)),
                ("issued_on", models.DateField(blank=True, null=True)),
                ("valid_from", models.DateField(blank=True, null=True)),
                ("valid_until", models.DateField(blank=True, null=True)),
                ("document_reference", models.CharField(blank=True, help_text="Internal/private reference to supporting evidence. Do not enter a public file URL.", max_length=255)),
                ("status", models.CharField(choices=[("draft", "Draft"), ("pending", "Pending verification"), ("verified", "Verified"), ("rejected", "Rejected"), ("revoked", "Revoked")], default="draft", max_length=12)),
                ("is_active", models.BooleanField(default=False, help_text="Operationally enabled after the approval has been verified.")),
                ("verified_at", models.DateTimeField(blank=True, null=True)),
                ("verification_notes", models.TextField(blank=True, max_length=1000)),
                ("business_entity", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="regulatory_approvals", to="stores.businessentity")),
                ("store", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="regulatory_approvals", to="stores.store")),
                ("terminal", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="regulatory_approvals", to="stores.posterminal")),
                ("verified_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="verified_regulatory_approvals", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "ordering": ["business_entity__registered_name", "approval_type", "-created_at"],
                "constraints": [
                    models.CheckConstraint(
                        condition=(
                            models.Q(("scope", "taxpayer"), ("store__isnull", True), ("terminal__isnull", True))
                            | models.Q(("scope", "branch"), ("store__isnull", False), ("terminal__isnull", True))
                            | models.Q(("scope", "terminal"), ("store__isnull", False), ("terminal__isnull", False))
                        ),
                        name="reg_approval_scope_shape",
                    ),
                ],
            },
        ),
    ]
