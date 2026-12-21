import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0019_capability_action"),
    ]

    operations = [
        migrations.CreateModel(
            name="ResourceCapability",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("is_active", models.BooleanField(default=True)),
                ("resource", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="capabilities", to="core.moduleresource")),
                ("action", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="resource_capabilities", to="core.capabilityaction")),
            ],
            options={
                "default_permissions": (),
                "ordering": ("resource_id", "action_id"),
                "constraints": [
                    models.UniqueConstraint(fields=("resource", "action"), name="core_resource_action_unique"),
                ],
            },
        ),
    ]
