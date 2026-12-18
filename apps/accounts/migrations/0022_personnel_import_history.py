from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("accounts", "0021_account_appearance")]
    operations = [
        migrations.CreateModel(
            name="PersonnelImportHistory",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("filename", models.CharField(max_length=255)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_count", models.PositiveIntegerField(default=0)),
                ("rejected_count", models.PositiveIntegerField(default=0)),
                ("rejected_rows", models.JSONField(default=list)),
                ("correction_expires_at", models.DateTimeField(db_index=True)),
                ("confirmation_digest", models.CharField(max_length=64, unique=True, editable=False)),
                ("actor", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
                ("business_entity", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="stores.businessentity")),
            ],
            options={"ordering": ["-created_at", "-pk"]},
        ),
    ]
