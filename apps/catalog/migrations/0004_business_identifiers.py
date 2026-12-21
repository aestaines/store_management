from django.db import migrations, models
from django.db.models.functions import Coalesce


def populate(apps, schema_editor):
    db = schema_editor.connection.alias
    products = apps.get_model("catalog", "Product").objects.using(db)
    variants = apps.get_model("catalog", "ProductVariant").objects.using(db)
    barcodes = apps.get_model("catalog", "ProductBarcode").objects.using(db)
    owner = products.filter(pk=models.OuterRef("product_id")).values("business_entity_id")[:1]
    variants.update(business_key=Coalesce(models.Subquery(owner), 0, output_field=models.BigIntegerField()))
    key = variants.filter(pk=models.OuterRef("variant_id")).values("business_key")[:1]
    barcodes.update(business_key=models.Subquery(key))


def check_reverse(apps, schema_editor):
    for model, field in (("ProductVariant", "sku"), ("ProductBarcode", "code")):
        rows = apps.get_model("catalog", model).objects.using(schema_editor.connection.alias)
        if rows.order_by().values(field).annotate(n=models.Count("pk")).filter(n__gt=1).exists():
            raise RuntimeError("Resolve duplicate business identifiers before restoring global uniqueness.")


class Migration(migrations.Migration):
    dependencies = [("catalog", "0003_product_business_entity")]
    operations = [
        migrations.AddField("productvariant", "business_key", models.PositiveBigIntegerField(default=0, editable=False), preserve_default=False),
        migrations.AddField("productbarcode", "business_key", models.PositiveBigIntegerField(default=0, editable=False), preserve_default=False),
        migrations.RunPython(populate, migrations.RunPython.noop),
        migrations.AddConstraint("productvariant", models.UniqueConstraint(fields=["business_key", "sku"], name="uniq_business_sku")),
        migrations.AddConstraint("productbarcode", models.UniqueConstraint(fields=["business_key", "code"], name="uniq_business_barcode")),
        migrations.AlterField("productvariant", "sku", models.CharField("SKU", max_length=40)),
        migrations.AlterField("productbarcode", "code", models.CharField(max_length=64)),
        migrations.RunPython(migrations.RunPython.noop, check_reverse),
    ]
