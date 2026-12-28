from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("sales", "0010_returnrequest")]

    operations = [
        migrations.CreateModel(
            name="SaleInvoice",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("sequence", models.PositiveBigIntegerField()),
                ("number", models.CharField(max_length=100)),
                ("issued_at", models.DateTimeField(auto_now_add=True)),
                ("business_entity", models.ForeignKey(on_delete=models.PROTECT, to="stores.businessentity")),
                ("sale", models.OneToOneField(on_delete=models.PROTECT, related_name="invoice", to="sales.sale")),
                ("series", models.ForeignKey(on_delete=models.PROTECT, related_name="allocations", to="sales.invoiceseries")),
            ],
            options={"constraints": [
                models.UniqueConstraint(fields=("series", "sequence"), name="uniq_invoice_series_sequence"),
                models.UniqueConstraint(fields=("business_entity", "number"), name="uniq_invoice_business_number"),
            ]},
        ),
    ]
