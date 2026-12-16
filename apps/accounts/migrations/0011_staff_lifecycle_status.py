from django.db import migrations, models


def backfill(apps, schema_editor):
    Membership = apps.get_model("accounts", "BusinessEntityStaffMembership")
    Membership.objects.using(schema_editor.connection.alias).filter(is_active=False).update(lifecycle_status="inactive")


class Migration(migrations.Migration):
    dependencies = [("accounts", "0010_personnel_photo")]
    operations = [
        migrations.AddField(model_name="businessentitystaffmembership", name="lifecycle_status", field=models.CharField(max_length=10, choices=[("pending", "Pending"), ("active", "Active"), ("inactive", "Inactive")], default="active")),
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
