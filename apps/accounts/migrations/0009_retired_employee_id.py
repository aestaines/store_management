from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("accounts", "0008_staff_employee_id")]
    operations = [
        migrations.CreateModel(
            name="RetiredEmployeeId",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("employee_id", models.CharField(max_length=50)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("business_entity", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="stores.businessentity")),
                ("membership", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="accounts.businessentitystaffmembership")),
            ],
            options={"constraints": [models.UniqueConstraint(fields=["business_entity", "employee_id"], name="uniq_retired_employee_id")]},
        ),
    ]
