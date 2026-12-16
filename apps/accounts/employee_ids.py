"""Shared validation for new employee identifiers; caller locks the business."""
from django.core.exceptions import ValidationError
from .models import BusinessEntityStaffMembership, RetiredEmployeeId


def validate_new_employee_id(entity, employee_id):
    employee_id = (employee_id or '').strip().upper()
    if not employee_id or len(employee_id) > 50:
        raise ValidationError("Employee ID is required and must not exceed 50 characters.")
    if BusinessEntityStaffMembership.objects.filter(business_entity=entity, employee_id__iexact=employee_id).exists():
        raise ValidationError("Employee ID is already assigned in this business.")
    if RetiredEmployeeId.objects.filter(business_entity=entity, employee_id__iexact=employee_id).exists():
        raise ValidationError("Employee ID has been retired in this business.")
    return employee_id
