from django.core.validators import RegexValidator
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("catalog", "0004_business_identifiers"), ("stores", "0014_store_unassigned_code_alter_store_code_and_more")]
    operations = [
        migrations.AddField(model_name="category", name="business_entity",
            field=models.ForeignKey("stores.BusinessEntity", null=True, blank=True,
                                    on_delete=models.PROTECT, related_name="+")),
        migrations.AlterField(model_name="category", name="name", field=models.CharField(max_length=120)),
        migrations.AddConstraint(model_name="category", constraint=models.UniqueConstraint(fields=["business_entity", "name"], name="catalog_category_name_biz")),
        migrations.AlterField(model_name="category", name="code", field=models.CharField("Code", max_length=6, validators=[RegexValidator(r"^[A-Z0-9]{2,6}$", "Use 2 to 6 capital letters or digits.")],
                            help_text="Short code used in generated SKUs, e.g. RICE.")),
        migrations.AddConstraint(model_name="category", constraint=models.UniqueConstraint(fields=["business_entity", "code"], name="catalog_category_code_biz")),
        migrations.AddField(model_name="brand", name="business_entity",
            field=models.ForeignKey("stores.BusinessEntity", null=True, blank=True,
                                    on_delete=models.PROTECT, related_name="+")),
        migrations.AlterField(model_name="brand", name="name", field=models.CharField(max_length=120)),
        migrations.AddConstraint(model_name="brand", constraint=models.UniqueConstraint(fields=["business_entity", "name"], name="catalog_brand_name_biz")),
        migrations.AddField(model_name="unitofmeasurement", name="business_entity",
            field=models.ForeignKey("stores.BusinessEntity", null=True, blank=True,
                                    on_delete=models.PROTECT, related_name="+")),
        migrations.AlterField(model_name="unitofmeasurement", name="name", field=models.CharField(max_length=50)),
        migrations.AddConstraint(model_name="unitofmeasurement", constraint=models.UniqueConstraint(fields=["business_entity", "name"], name="catalog_unit_name_biz")),
        migrations.AlterField(model_name="unitofmeasurement", name="abbreviation", field=models.CharField(max_length=10)),
        migrations.AddConstraint(model_name="unitofmeasurement", constraint=models.UniqueConstraint(fields=["business_entity", "abbreviation"], name="catalog_unit_abbreviation_biz")),
    ]
