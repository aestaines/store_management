from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0004_business_identifiers"),
    ]

    operations = [
        migrations.AddField(
            model_name=name,
            name="business_entity",
            field=models.ForeignKey(
                blank=True, null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="stores.businessentity",
            ),
        )
        for name in ("category", "brand", "unitofmeasurement")
    ]
