from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("commerce", "0009_order_preparation_delivery"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="DriverCashCollection",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("amount", models.DecimalField(decimal_places=2, max_digits=24)),
                ("reference", models.CharField(max_length=80)),
                ("reported_at", models.DateTimeField(auto_now_add=True)),
                ("driver", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("reported_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("order", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="driver_cash", to="commerce.orderrequest")),
            ],
            options={"default_permissions": (), "ordering": ["-reported_at", "-pk"],
                "constraints": [models.CheckConstraint(condition=models.Q(amount__gt=0), name="driver_cash_positive")]},
        ),
        migrations.CreateModel(
            name="DriverCashRemittance",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("key", models.UUIDField(editable=False, unique=True)),
                ("amount", models.DecimalField(decimal_places=2, max_digits=24)),
                ("reference", models.CharField(max_length=80)),
                ("received_at", models.DateTimeField(auto_now_add=True)),
                ("collection", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="remittances", to="commerce.drivercashcollection")),
                ("received_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
            options={"default_permissions": (), "ordering": ["-received_at", "-pk"],
                "constraints": [
                    models.CheckConstraint(condition=models.Q(amount__gt=0), name="driver_remittance_positive"),
                    models.UniqueConstraint(fields=("collection", "reference"), name="driver_remittance_reference"),
                ]},
        ),
        migrations.AlterField(
            model_name="ordernotice",
            name="status",
            field=models.CharField(max_length=24, choices=[
                ("submitted", "Submitted"), ("review", "Under review"), ("confirmed", "Confirmed"),
                ("ready", "Ready for pickup"), ("dispatched", "Out for delivery"), ("completed", "Completed"),
                ("rejected", "Rejected"), ("cancelled", "Cancelled"), ("payment_review", "Payment proof submitted"),
                ("payment_verified", "Transfer verified"), ("payment_declined", "Payment proof declined"),
                ("payment_collected", "Payment recorded at fulfillment"), ("credit_linked", "Credit sale recorded"),
                ("sale_posted", "Order posted to sales"), ("preparing", "Order being prepared"),
                ("prepared", "Order prepared"), ("picked_up", "Order picked up"), ("delivered", "Order delivered"),
                ("cod_reported", "Driver reported COD cash received"),
            ]),
        ),
    ]
