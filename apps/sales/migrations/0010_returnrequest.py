from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("sales", "0009_invoice_series"),
    ]

    operations = [
        migrations.CreateModel(
            name="ReturnRequest",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("submitted", models.DateTimeField(auto_now_add=True)),
                ("reason", models.CharField(max_length=255)),
                ("method", models.CharField(max_length=15)),
                ("lines", models.JSONField()),
                ("amount", models.DecimalField(max_digits=14, decimal_places=2)),
                ("decided", models.DateTimeField(null=True)),
                ("rejection", models.CharField(blank=True, max_length=255)),
                ("requester", models.ForeignKey(on_delete=models.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("reviewer", models.ForeignKey(null=True, on_delete=models.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("sale", models.ForeignKey(on_delete=models.PROTECT, related_name="return_requests", to="sales.sale")),
                ("result", models.OneToOneField(null=True, on_delete=models.PROTECT, related_name="proposal", to="sales.salereturn")),
            ],
        ),
    ]
