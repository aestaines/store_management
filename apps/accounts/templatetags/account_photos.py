from django import template
from apps.accounts.views import _profile_photo_queryset

register = template.Library()

@register.simple_tag
def has_account_photo(user):
    return user.is_authenticated and user.is_active and _profile_photo_queryset(user).exists()
