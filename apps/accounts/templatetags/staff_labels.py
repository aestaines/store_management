from django import template

from apps.accounts.role_display import staff_role_label

register = template.Library()
register.filter("staff_role_label", staff_role_label)
