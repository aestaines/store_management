from django.db import migrations


def copy_references(apps, schema_editor):
    alias = schema_editor.connection.alias
    Product = apps.get_model("catalog", "Product")
    Subcategory = apps.get_model("catalog", "Subcategory")
    Conversion = apps.get_model("catalog", "UnitConversion")
    cache = {}

    def owned(row, owner):
        if row.business_entity_id == owner:
            return row
        if row.business_entity_id is not None:
            raise RuntimeError("Foreign-owned catalog reference requires manual reconciliation.")
        key = (row._meta.label, row.pk, owner)
        if key not in cache:
            fields = {f.attname: getattr(row, f.attname)
                      for f in row._meta.concrete_fields
                      if not f.primary_key and f.name not in
                      ("business_entity", "created_at", "updated_at")}
            from django.db.models import Q
            identity = Q(name=row.name)
            for field in ("code", "abbreviation"):
                if field in fields:
                    identity |= Q(**{field: fields[field]})
            matches = list(type(row).objects.using(alias).filter(
                identity, business_entity_id=owner))
            if matches:
                if len(matches) != 1 or any(
                    getattr(matches[0], field) != value for field, value in fields.items()
                ):
                    raise RuntimeError("Conflicting catalog reference requires manual reconciliation.")
                cache[key] = matches[0]
            else:
                cache[key] = type(row).objects.using(alias).create(
                    business_entity_id=owner, **fields)
        return cache[key]

    for product in Product.objects.using(alias).exclude(
            business_entity_id=None).iterator():
        owner = product.business_entity_id
        changes = {}
        for field in ("category", "brand", "base_unit", "purchase_unit", "selling_unit"):
            row = getattr(product, field)
            if row is not None:
                changes[field + "_id"] = owned(row, owner).pk
        if product.subcategory_id:
            sub = product.subcategory
            if sub.category_id != product.category_id:
                raise RuntimeError("Invalid product subcategory requires reconciliation.")
            category_id = changes["category_id"]
            if category_id != sub.category_id:
                new, _ = Subcategory.objects.using(alias).get_or_create(
                    category_id=category_id, name=sub.name,
                    defaults={"description": sub.description, "is_active": sub.is_active})
                changes["subcategory_id"] = new.pk
        Product.objects.using(alias).filter(pk=product.pk).update(**changes)
        for conversion in Conversion.objects.using(alias).filter(product_id=product.pk):
            Conversion.objects.using(alias).filter(pk=conversion.pk).update(
                from_unit_id=owned(conversion.from_unit, owner).pk,
                to_unit_id=owned(conversion.to_unit, owner).pk)


class Migration(migrations.Migration):
    dependencies = [("catalog", "0006_reference_tenant_uniqueness")]
    operations = [migrations.RunPython(copy_references)]
