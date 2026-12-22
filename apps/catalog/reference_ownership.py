"""Tenant reference checks for catalog write boundaries."""
from django.core.exceptions import ValidationError


def validate_product_references(product):
    owner = product.business_entity_id
    errors = {}
    for field in ("category", "brand", "base_unit", "purchase_unit", "selling_unit"):
        if getattr(product, field + "_id", None) is not None:
            if getattr(product, field).business_entity_id != owner:
                errors[field] = "Choose a reference belonging to the product's business."
    if product.subcategory_id:
        if product.subcategory.category_id != product.category_id:
            errors["subcategory"] = "Choose a subcategory of the selected category."
    if errors:
        raise ValidationError(errors)


def validate_conversion_references(conversion):
    if not conversion.from_unit_id or not conversion.to_unit_id:
        return
    owner = conversion.from_unit.business_entity_id
    errors = {}
    if conversion.to_unit.business_entity_id != owner:
        errors["to_unit"] = "Both units must belong to the same business."
    if conversion.product_id and conversion.product.business_entity_id != owner:
        errors["product"] = "The product and units must belong to the same business."
    if errors:
        raise ValidationError(errors)
