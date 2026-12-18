from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("accounts", "0019_account_profile_photo")]
    operations = [
        migrations.CreateModel(
            name="PersonnelPermissionOverride",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code", models.CharField(max_length=80)),
                ("decision", models.CharField(max_length=5, choices=[("allow", "Allow"), ("deny", "Deny")])),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("membership", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="permission_overrides", to="accounts.businessentitystaffmembership")),
            ],
            options={
                "ordering": ["membership_id", "code"],
                "constraints": [
                    models.UniqueConstraint(fields=["membership", "code"], name="uniq_staff_permission_override"),
                    models.CheckConstraint(condition=models.Q(decision__in=["allow", "deny"]), name="staff_override_valid_decision"),
                ],
            },
        ),
    ]
