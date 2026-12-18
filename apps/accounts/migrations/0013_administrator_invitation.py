from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0012_business_permission_grant")]

    operations = [
        migrations.CreateModel(
            name="AdministratorInvitation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("email", models.EmailField(max_length=254)),
                ("code_hash", models.CharField(max_length=64, unique=True)),
                ("expires_at", models.DateTimeField()),
                ("business", models.ForeignKey(on_delete=models.CASCADE, to="stores.businessentity")),
                ("invited_by", models.ForeignKey(on_delete=models.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("business", "email"), name="unique_admin_invite_email"),
                ],
            },
        ),
    ]
