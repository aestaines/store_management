from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("accounts", "0020_personnel_permission_override")]
    operations = [
        migrations.CreateModel(
            name="AccountAppearance",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("palette", models.CharField(choices=[("signature", "AESBizNiz Signature"), ("modern", "Modern Light"), ("emerald", "Emerald Green"), ("purple", "Royal Purple"), ("slate", "Slate Gray")], default="signature", max_length=16)),
                ("mode", models.CharField(choices=[("light", "Light"), ("dark", "Dark"), ("system", "System")], default="light", max_length=8)),
                ("user", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="appearance", to=settings.AUTH_USER_MODEL)),
            ],
        ),
    ]
