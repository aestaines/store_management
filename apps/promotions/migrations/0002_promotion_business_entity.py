from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("promotions", "0001_initial"),
        ("stores", "0013_business_entity_primary_owner"),
    ]

    operations = [
        migrations.AddField(
            model_name="promotion",
            name="business_entity",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=models.PROTECT,
                related_name="promotions", to="stores.businessentity",
            ),
        ),
    ]
