"""Copy definitions by historical usage without guessing ownership of unused labels."""
from django.db import migrations

STANDARD = ("Rent", "Electricity", "Water", "Internet", "Salaries", "Transportation",
            "Supplies", "Maintenance", "Miscellaneous")


def split_categories(apps, schema_editor):
    alias = schema_editor.connection.alias
    categories = apps.get_model("expenses", "ExpenseCategory").objects.using(alias)
    expenses = apps.get_model("expenses", "Expense").objects.using(alias)
    businesses = list(apps.get_model("stores", "BusinessEntity").objects.using(alias).values_list("pk", flat=True))
    for original in categories.filter(business_entity_id=None).order_by("pk"):
        previous = expenses.filter(category_id=original.pk, store__business_entity_id__isnull=False)
        owners = set(previous.order_by().values_list("store__business_entity_id", flat=True).distinct())
        if original.name in STANDARD:
            owners.update(businesses)
        for business_id in sorted(owners):
            local, _ = categories.get_or_create(
                business_entity_id=business_id, name=original.name, defaults={"is_active": original.is_active},
            )
            previous.filter(store__business_entity_id=business_id).update(category_id=local.pk)


class Migration(migrations.Migration):
    dependencies = [("expenses", "0002_category_ownership")]
    # A later rename or same-name creation cannot safely be collapsed back to a global name.
    operations = [migrations.RunPython(split_categories, atomic=True)]
