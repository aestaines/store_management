from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("customers", "0003_customer_bnpc_booklet_verified_and_more"),
        ("stores", "0014_store_unassigned_code_alter_store_code_and_more"),
    ]
    operations = [
        migrations.AddField(
            model_name="customer",
            name="business_entity",
            field=models.ForeignKey(
                blank=True, null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="customers",
                to="stores.businessentity",
            ),
        ),
    ]
