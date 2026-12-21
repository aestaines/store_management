from django.db import migrations, models
from django.db.models.functions import Coalesce


def check_reverse(apps, schema_editor):
    suppliers = apps.get_model("suppliers", "Supplier").objects.using(schema_editor.connection.alias)
    if suppliers.order_by().values("name").annotate(n=models.Count("pk")).filter(n__gt=1).exists():
        raise RuntimeError("Resolve duplicate supplier names before restoring global uniqueness.")


class Migration(migrations.Migration):
    dependencies = [("suppliers", "0002_supplier_business_entity")]
    operations = [
        migrations.AddField("supplier", "business_key", models.GeneratedField(
            expression=Coalesce("business_entity_id", 0, output_field=models.BigIntegerField()),
            output_field=models.PositiveBigIntegerField(), db_persist=True,
        )),
        migrations.AddConstraint("supplier", models.UniqueConstraint(fields=["business_key", "name"], name="uniq_business_supplier")),
        migrations.AlterField("supplier", "name", models.CharField(max_length=150)),
        migrations.RunPython(migrations.RunPython.noop, check_reverse),
    ]
