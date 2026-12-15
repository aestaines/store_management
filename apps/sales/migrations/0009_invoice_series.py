# Generated for taxpayer-, branch- and terminal-scoped invoice series.
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("sales", "0008_sale_terminal"),
        ("stores", "0011_regulatory_approval"),
    ]

    operations = [
        migrations.CreateModel(
            name="InvoiceSeries",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("scope", models.CharField(choices=[("taxpayer", "Taxpayer"), ("branch", "Branch"), ("terminal", "POS terminal")], default="taxpayer", max_length=12)),
                ("document_type", models.CharField(help_text="Document type/code supported by the taxpayer's actual authorization.", max_length=50)),
                ("prefix", models.CharField(blank=True, max_length=40)),
                ("suffix", models.CharField(blank=True, max_length=40)),
                ("number_start", models.PositiveBigIntegerField()),
                ("number_end", models.PositiveBigIntegerField()),
                ("next_number", models.PositiveBigIntegerField()),
                ("status", models.CharField(choices=[("draft", "Draft"), ("active", "Active"), ("exhausted", "Exhausted"), ("suspended", "Suspended"), ("closed", "Closed")], default="draft", max_length=12)),
                ("effective_from", models.DateField(blank=True, null=True)),
                ("effective_until", models.DateField(blank=True, null=True)),
                ("warning_threshold_1", models.PositiveSmallIntegerField(default=70)),
                ("warning_threshold_2", models.PositiveSmallIntegerField(default=85)),
                ("warning_threshold_3", models.PositiveSmallIntegerField(default=95)),
                ("activated_at", models.DateTimeField(blank=True, null=True)),
                ("notes", models.TextField(blank=True, max_length=1000)),
                ("activated_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="activated_invoice_series", to=settings.AUTH_USER_MODEL)),
                ("business_entity", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="invoice_series", to="stores.businessentity")),
                ("regulatory_approval", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="invoice_series", to="stores.regulatoryapproval")),
                ("replaces_series", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="replacement_series", to="sales.invoiceseries")),
                ("store", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="invoice_series", to="stores.store")),
                ("terminal", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="invoice_series", to="stores.posterminal")),
            ],
            options={
                "ordering": ["business_entity__registered_name", "document_type", "number_start"],
                "constraints": [
                    models.CheckConstraint(
                        condition=(
                            models.Q(("scope", "taxpayer"), ("store__isnull", True), ("terminal__isnull", True))
                            | models.Q(("scope", "branch"), ("store__isnull", False), ("terminal__isnull", True))
                            | models.Q(("scope", "terminal"), ("store__isnull", False), ("terminal__isnull", False))
                        ),
                        name="invoice_series_scope_shape",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("number_start__lte", models.F("number_end"))),
                        name="invoice_series_valid_range",
                    ),
                    models.CheckConstraint(
                        condition=(
                            models.Q(("next_number__gte", models.F("number_start")))
                            & models.Q(("next_number__lte", models.F("number_end") + 1))
                        ),
                        name="invoice_series_cursor_range",
                    ),
                    models.CheckConstraint(
                        condition=(
                            models.Q(("warning_threshold_1__gt", 0))
                            & models.Q(("warning_threshold_1__lt", models.F("warning_threshold_2")))
                            & models.Q(("warning_threshold_2__lt", models.F("warning_threshold_3")))
                            & models.Q(("warning_threshold_3__lt", 100))
                        ),
                        name="invoice_series_warning_order",
                    ),
                ],
            },
        ),
    ]
