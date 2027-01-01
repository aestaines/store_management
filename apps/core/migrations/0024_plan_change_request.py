from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0023_administrator_capability_grant"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="PlanChangeRequest",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("proposal", models.JSONField()),
                ("status", models.CharField(max_length=16, default="pending")),
                ("reason", models.CharField(blank=True, max_length=500)),
                ("owner", models.ForeignKey(on_delete=models.PROTECT, to=settings.AUTH_USER_MODEL)),
                ("subscription", models.ForeignKey(on_delete=models.PROTECT, to="core.businesssubscription")),
                ("target", models.ForeignKey(on_delete=models.PROTECT, to="core.subscriptionplan")),
            ],
            options={"default_permissions": ()},
        )
    ]
