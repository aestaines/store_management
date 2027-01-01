from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("expenses", "0001_initial"),
        ("stores", "0016_owneroperatingbranch"),
    ]
    operations = [
        migrations.AddField(
            model_name="expensecategory", name="business_entity",
            field=models.ForeignKey(to="stores.businessentity", null=True, blank=True,
                                    related_name="expense_categories", on_delete=models.PROTECT),
        ),
        migrations.AlterField(
            model_name="expensecategory", name="name", field=models.CharField(max_length=100),
        ),
        migrations.AddConstraint(
            model_name="expensecategory",
            constraint=models.UniqueConstraint(fields=["business_entity", "name"],
                                               name="expense_category_business_name"),
        ),
    ]
