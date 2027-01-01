from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("sales", "0011_saleinvoice")]

    operations = [
        migrations.CreateModel(
            name="ShiftPolicy",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("enabled", models.BooleanField(default=False)),
                ("business", models.OneToOneField(on_delete=models.PROTECT, to="stores.businessentity")),
            ],
        ),
        migrations.CreateModel(
            name="CashierShift",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("opened_at", models.DateTimeField(auto_now_add=True)),
                ("opening", models.DecimalField(decimal_places=2, max_digits=14)),
                ("active", models.BooleanField(default=True, null=True)),
                ("closed_at", models.DateTimeField(null=True)),
                ("counted", models.DecimalField(decimal_places=2, max_digits=14, null=True)),
                ("summary", models.JSONField(default=dict)),
                ("cashier", models.ForeignKey(on_delete=models.PROTECT, to=settings.AUTH_USER_MODEL)),
                ("closed_by", models.ForeignKey(null=True, on_delete=models.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("store", models.ForeignKey(on_delete=models.PROTECT, to="stores.store")),
                ("terminal", models.ForeignKey(on_delete=models.PROTECT, to="stores.posterminal")),
            ],
            options={"constraints": [models.UniqueConstraint(fields=("terminal", "active"), name="one_live_shift_per_terminal")]},
        ),
        migrations.CreateModel(
            name="ShiftEvent",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("operation", models.CharField(max_length=16)),
                ("amount", models.DecimalField(decimal_places=2, max_digits=14)),
                ("note", models.CharField(blank=True, max_length=240)),
                ("key", models.UUIDField(unique=True)),
                ("actor", models.ForeignKey(on_delete=models.PROTECT, to=settings.AUTH_USER_MODEL)),
                ("shift", models.ForeignKey(on_delete=models.PROTECT, related_name="events", to="sales.cashiershift")),
            ],
        ),
        migrations.AddField(model_name="sale", name="shift",
                            field=models.ForeignKey(blank=True, null=True, on_delete=models.PROTECT, to="sales.cashiershift")),
    ]
