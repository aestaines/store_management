from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("suppliers", "0001_initial"),
        ("stores", "0014_store_unassigned_code_alter_store_code_and_more"),
    ]
    operations = [
        migrations.AddField(
            model_name="supplier",
            name="business_entity",
            field=models.ForeignKey(
                blank=True, null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="suppliers",
                to="stores.businessentity",
            ),
        ),
    ]
