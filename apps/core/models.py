from django.db import models


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class RegisteredModule(models.Model):
    """Deployment metadata only. Never use presence here as an access grant."""

    key = models.CharField(max_length=100, primary_key=True)
    plugin = models.CharField(max_length=80)
    definition = models.JSONField()
    available = models.BooleanField(default=False)
    label_override = models.CharField(max_length=120, blank=True)
    sort_order = models.PositiveIntegerField(default=0)
    visible = models.BooleanField(default=False)

    class Meta:
        default_permissions = ()
