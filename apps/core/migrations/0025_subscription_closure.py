from django.db import migrations, models


def identify_cancellations(apps, schema_editor):
    alias = schema_editor.connection.alias
    subscriptions = apps.get_model("core", "BusinessSubscription").objects.using(alias)
    changes = apps.get_model("core", "PlanChangeRequest").objects.using(alias)
    for item in changes.filter(status="cancelled").select_related("subscription").iterator():
        sub = item.subscription
        if (not sub.is_active and sub.ends_at and sub.plan_id == item.target_id
                and item.proposal.get("state", {}).get("end") == sub.ends_at.isoformat()):
            subscriptions.filter(pk=sub.pk).update(closure="cancelled")


class Migration(migrations.Migration):
    dependencies = [("core", "0024_plan_change_request")]
    operations = [
        migrations.AddField(
            model_name="businesssubscription", name="closure",
            field=models.CharField(max_length=10, blank=True, default="",
                                   choices=[("cancelled", "Cancelled"), ("terminated", "Terminated")]),
        ),
        migrations.RunPython(identify_cancellations, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="businesssubscription",
            constraint=models.CheckConstraint(
                condition=models.Q(closure="") | models.Q(is_active=False, closure__in=["cancelled", "terminated"]),
                name="core_closed_subscription_inactive",
            ),
        ),
    ]
