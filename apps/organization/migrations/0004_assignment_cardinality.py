from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("organization", "0003_organizationunittype")]
    operations = [
        migrations.RemoveConstraint(model_name="personnelpositionassignment", name="org_current_position_member"),
        migrations.AlterField(model_name="reportingrelationship", name="membership", field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="reporting_relationships", to="accounts.businessentitystaffmembership")),
        *[operation for name in ("personnelpositionassignment", "reportingrelationship") for operation in (
            migrations.AddField(model_name=name, name="is_primary", field=models.BooleanField(default=True)),
            migrations.AddField(model_name=name, name="ended_at", field=models.DateTimeField(blank=True, null=True)),
        )],
    ]
