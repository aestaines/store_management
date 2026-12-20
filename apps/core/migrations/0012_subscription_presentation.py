from django.db import migrations, models


def populate_names(apps, schema_editor):
    Plan = apps.get_model("core", "SubscriptionPlan")
    for plan in Plan.objects.using(schema_editor.connection.alias).all().iterator():
        plan.display_name = " ".join(
            word.upper() if word.lower() in {"pos", "erp", "hris"} else word.capitalize()
            for word in plan.code.replace("-", " ").replace("_", " ").split()
        )
        plan.save(using=schema_editor.connection.alias, update_fields=["display_name"])


class Migration(migrations.Migration):
    dependencies = [("core", "0011_chat_media")]
    operations = [
        migrations.AddField("subscriptionplan", "display_name", models.CharField(max_length=120, blank=True, default="")),
        migrations.AddField("subscriptionplan", "description", models.TextField(max_length=1000, blank=True, default="")),
        migrations.AddField("subscriptionplan", "display_order", models.PositiveIntegerField(default=0)),
        migrations.AddField("subscriptionplan", "marketing_label", models.CharField(max_length=60, blank=True, default="")),
        migrations.AddField("subscriptionplan", "is_featured", models.BooleanField(default=False)),
        migrations.RunPython(populate_names, migrations.RunPython.noop),
    ]
