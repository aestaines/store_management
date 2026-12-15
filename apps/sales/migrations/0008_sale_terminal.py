from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("sales", "0007_sale_prices_include_tax"),
        ("stores", "0010_registration_verification"),
    ]

    operations = [
        migrations.AddField(
            model_name="sale",
            name="terminal",
            field=models.ForeignKey(
                blank=True,
                help_text="POS terminal that issued this sale. Null for legacy or non-POS sales.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="sales",
                to="stores.posterminal",
            ),
        ),
    ]
