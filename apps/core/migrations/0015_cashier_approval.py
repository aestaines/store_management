from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0014_branch_role_approval")]
    operations = [
        migrations.CreateModel(
            name="CashierApproval",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("snapshot", models.JSONField(default=dict)),
                ("member", models.OneToOneField(on_delete=models.CASCADE,
                                               to="accounts.businessentitystaffmembership")),
            ],
            options={"default_permissions": ()},
        ),
    ]
