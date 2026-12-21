from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0002_product_is_bnpc_5_eligible_and_more"),
        ("stores", "0014_store_unassigned_code_alter_store_code_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="product",
            name="business_entity",
            field=models.ForeignKey(
                blank=True, null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="catalog_products",
                to="stores.businessentity",
            ),
        ),
    ]
