from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("sales", "0013_drawer_handover")]
    operations = [
        migrations.CreateModel(
            name="CashRefund",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("event", models.OneToOneField(null=True, on_delete=models.PROTECT, to="sales.shiftevent")),
                ("returned", models.OneToOneField(on_delete=models.PROTECT, related_name="cash_payout", to="sales.salereturn")),
                ("store", models.ForeignKey(on_delete=models.PROTECT, to="stores.store")),
            ],
        ),
    ]
