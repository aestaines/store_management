from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("accounts", "0011_staff_lifecycle_status")]

    operations = [
        migrations.CreateModel(
            name="BusinessPermissionGrant",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code", models.CharField(max_length=80)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("membership", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="permission_grants", to="accounts.businessentitymembership")),
            ],
            options={
                "ordering": ["membership_id", "code"],
                "constraints": [models.UniqueConstraint(fields=("membership", "code"), name="uniq_business_permission_grant")],
            },
        ),
    ]
