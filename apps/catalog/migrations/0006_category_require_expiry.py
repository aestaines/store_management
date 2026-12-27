from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("catalog", "0005_catalog_business_scope")]
    operations = [
        migrations.AddField(
            model_name="category", name="require_expiry",
            field=models.BooleanField(
                "Require expiry tracking on new products", default=False,
                help_text="New products in this category track batches and expiry. Existing stock is unchanged.")),
    ]
