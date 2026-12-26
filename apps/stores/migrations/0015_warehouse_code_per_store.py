from django.db import migrations, models


def check_global_codes(apps, schema_editor):
    warehouses = apps.get_model("stores", "Warehouse").objects.using(schema_editor.connection.alias)
    if warehouses.order_by().values("code").annotate(n=models.Count("pk")).filter(n__gt=1).exists():
        raise RuntimeError("Resolve repeated warehouse codes across branches before reversing 0015.")


class Migration(migrations.Migration):
    dependencies = [("stores", "0014_store_unassigned_code_alter_store_code_and_more")]

    operations = [
        migrations.AddConstraint(
            model_name="warehouse",
            constraint=models.UniqueConstraint(fields=("store", "code"), name="uniq_warehouse_code_per_store"),
        ),
        migrations.AlterField(model_name="warehouse", name="code", field=models.CharField(max_length=30)),
        migrations.RunPython(migrations.RunPython.noop, reverse_code=check_global_codes),
    ]
