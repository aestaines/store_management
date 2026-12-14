from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("sales", "0005_alter_paymentproof_image"),
    ]

    operations = [
        migrations.AddField(
            model_name="saleitem",
            name="tax_type",
            field=models.CharField(
                blank=True,
                help_text="Tax classification captured when the sale was completed.",
                max_length=10,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="saleitem",
            name="tax_rate",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                help_text="Tax rate captured when the sale was completed.",
                max_digits=5,
                null=True,
            ),
        ),
    ]
