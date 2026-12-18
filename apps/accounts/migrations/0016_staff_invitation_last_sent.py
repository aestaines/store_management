from django.db import migrations, models


def preserve_existing_cooldowns(apps, schema_editor):
    Invitation = apps.get_model("accounts", "PersonnelInvitation")
    Membership = apps.get_model("accounts", "BusinessEntityStaffMembership")
    for invitation in Invitation.objects.using(schema_editor.connection.alias).iterator():
        Membership.objects.using(schema_editor.connection.alias).filter(pk=invitation.membership_id).update(
            invitation_last_sent_at=invitation.created_at
        )


class Migration(migrations.Migration):
    dependencies = [("accounts", "0015_staff_restricted_login")]
    operations = [
        migrations.AddField(
            model_name="businessentitystaffmembership",
            name="invitation_last_sent_at",
            field=models.DateTimeField(null=True, blank=True, editable=False),
        ),
        migrations.RunPython(preserve_existing_cooldowns, migrations.RunPython.noop),
    ]
