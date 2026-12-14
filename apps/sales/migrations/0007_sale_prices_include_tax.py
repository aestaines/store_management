from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("sales", "0006_saleitem_tax_snapshots"),
    ]

    operations = [
        migrations.AddField(
            model_name="sale",
            name="prices_include_tax",
            field=models.BooleanField(
                blank=True,
                help_text="Pricing mode captured when the sale was completed. Null for legacy sales.",
                null=True,
            ),
        ),
    ]
