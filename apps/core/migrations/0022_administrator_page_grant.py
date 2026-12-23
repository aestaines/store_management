from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0021_page_registry"),
    ]

    operations = [
        migrations.CreateModel(
            name="AdministratorPageGrant",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("membership", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="page_grants", to="accounts.businessentitymembership")),
                ("page", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="core.registeredpage")),
            ],
            options={
                "default_permissions": (),
                "constraints": [models.UniqueConstraint(fields=("membership", "page"), name="core_admin_page_unique")],
            },
        ),
    ]
