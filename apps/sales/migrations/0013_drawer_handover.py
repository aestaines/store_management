from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("sales", "0012_cashier_shift")]
    operations = [
        migrations.AddField(model_name="cashiershift", name="previous",
                            field=models.OneToOneField(null=True, related_name="successor",
                                                      on_delete=models.PROTECT, to="sales.cashiershift")),
        migrations.AddField(model_name="cashiershift", name="received",
                            field=models.DecimalField(max_digits=14, decimal_places=2, null=True)),
        migrations.AddField(model_name="cashiershift", name="retained",
                            field=models.DecimalField(max_digits=14, decimal_places=2, null=True)),
        migrations.AddField(model_name="cashiershift", name="recipient",
                            field=models.CharField(blank=True, max_length=120)),
    ]
