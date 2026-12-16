from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("accounts", "0009_retired_employee_id")]
    operations = [
        migrations.CreateModel(
            name="PersonnelPhoto",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("content", models.BinaryField(editable=False)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("membership", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="photo", to="accounts.businessentitystaffmembership")),
            ],
        ),
    ]
