from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("accounts", "0017_personnel_acceptance_throttle")]
    operations = [
        migrations.CreateModel(
            name="PersonnelTemporaryCredential",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("password_hash", models.CharField(editable=False, max_length=128)),
                ("expires_at", models.DateTimeField(db_index=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("issued_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
                ("membership", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="temporary_credential", to="accounts.businessentitystaffmembership")),
            ],
        ),
    ]
