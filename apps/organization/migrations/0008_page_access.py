import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("organization", "0007_job_position_capability"),
        ("core", "0021_page_registry"),
    ]

    operations = [
        migrations.CreateModel(
            name="JobPositionPageAccess",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("is_allowed", models.BooleanField(default=False)),
                ("position", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                                               related_name="page_grants", to="organization.jobposition")),
                ("page", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="core.registeredpage")),
            ],
            options={"default_permissions": (), "constraints": [
                models.UniqueConstraint(fields=("position", "page"), name="org_position_page_unique"),
            ]},
        ),
        migrations.CreateModel(
            name="PersonnelPageOverride",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("decision", models.CharField(choices=[("allow", "Allow"), ("deny", "Deny")], max_length=5)),
                ("membership", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                                                 related_name="page_overrides", to="accounts.businessentitystaffmembership")),
                ("page", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="core.registeredpage")),
            ],
            options={"default_permissions": (), "constraints": [
                models.UniqueConstraint(fields=("membership", "page"), name="org_member_page_unique"),
                models.CheckConstraint(condition=models.Q(decision__in=["allow", "deny"]),
                                       name="org_page_override_valid"),
            ]},
        ),
    ]
