import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("organization", "0006_position_access_policy"),
        ("core", "0020_resource_capability"),
    ]

    operations = [
        migrations.CreateModel(
            name="JobPositionCapability",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("is_active", models.BooleanField(default=True)),
                ("position", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="capability_grants", to="organization.jobposition")),
                ("capability", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="position_grants", to="core.resourcecapability")),
            ],
            options={
                "default_permissions": (),
                "ordering": ("position_id", "capability_id"),
                "constraints": [
                    models.UniqueConstraint(fields=("position", "capability"), name="org_position_capability_unique"),
                ],
            },
        ),
    ]
