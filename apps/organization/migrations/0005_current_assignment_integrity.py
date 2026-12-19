from django.db import migrations, models
from django.db.models import Count


def validate_existing(apps, schema_editor):
    for model_name, fields, filters in (
        ("PersonnelPositionAssignment", ["membership_id"], {}),
        ("ReportingRelationship", ["membership_id", "supervisor_id"], {}),
        ("ReportingRelationship", ["membership_id"], {"is_primary": True}),
    ):
        model = apps.get_model("organization", model_name)
        if model.objects.using(schema_editor.connection.alias).filter(ended_at__isnull=True, **filters).values(*fields).annotate(total=Count("pk")).filter(total__gt=1).exists():
            raise RuntimeError("Reconcile duplicate current organization assignments before migration; no records were removed.")


class Migration(migrations.Migration):
    dependencies = [("organization", "0004_assignment_cardinality")]
    operations = [
        migrations.RunPython(validate_existing, migrations.RunPython.noop),
        migrations.AddField(model_name="personnelpositionassignment", name="current_member_key", field=models.GeneratedField(expression=models.Case(models.When(ended_at__isnull=True, then=models.F("membership_id")), default=models.Value(None)), output_field=models.BigIntegerField(), db_persist=True)),
        migrations.AddField(model_name="reportingrelationship", name="current_supervisor_key", field=models.GeneratedField(expression=models.Case(models.When(ended_at__isnull=True, then=models.F("supervisor_id")), default=models.Value(None)), output_field=models.BigIntegerField(), db_persist=True)),
        migrations.AddField(model_name="reportingrelationship", name="primary_member_key", field=models.GeneratedField(expression=models.Case(models.When(ended_at__isnull=True, is_primary=True, then=models.F("membership_id")), default=models.Value(None)), output_field=models.BigIntegerField(), db_persist=True)),
        migrations.AddConstraint(model_name="personnelpositionassignment", constraint=models.UniqueConstraint(fields=["current_member_key"], name="org_one_current_position")),
        migrations.AddConstraint(model_name="reportingrelationship", constraint=models.UniqueConstraint(fields=["membership", "current_supervisor_key"], name="org_unique_current_supervisor")),
        migrations.AddConstraint(model_name="reportingrelationship", constraint=models.UniqueConstraint(fields=["primary_member_key"], name="org_one_primary_supervisor")),
    ]
