from django.db import migrations, models
import django.db.models.deletion


def migrate_types(apps, schema_editor):
    Unit = apps.get_model("organization", "OrganizationUnit")
    Kind = apps.get_model("organization", "OrganizationUnitType")
    db = schema_editor.connection.alias
    for unit in Unit.objects.using(db).all().iterator():
        kind, _ = Kind.objects.using(db).get_or_create(business_entity_id=unit.business_entity_id, name=unit.unit_type)
        Unit.objects.using(db).filter(pk=unit.pk).update(kind_id=kind.pk)


def restore_labels(apps, schema_editor):
    Unit = apps.get_model("organization", "OrganizationUnit")
    db = schema_editor.connection.alias
    for unit in Unit.objects.using(db).select_related("kind").iterator():
        Unit.objects.using(db).filter(pk=unit.pk).update(unit_type=unit.kind.name)


class Migration(migrations.Migration):
    dependencies = [("organization", "0002_reportingrelationship")]
    operations = [
        migrations.CreateModel(name="OrganizationUnitType", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("created_at", models.DateTimeField(auto_now_add=True)),
            ("updated_at", models.DateTimeField(auto_now=True)),
            ("name", models.CharField(max_length=60)),
            ("is_active", models.BooleanField(default=True)),
            ("business_entity", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="stores.businessentity")),
        ], options={"constraints": [models.UniqueConstraint(fields=("business_entity", "name"), name="org_type_business_name")]}),
        migrations.AddField(model_name="organizationunit", name="kind", field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, to="organization.organizationunittype")),
        migrations.RunPython(migrate_types, restore_labels),
        migrations.AlterField(model_name="organizationunit", name="unit_type", field=models.CharField(max_length=60, default="")),
        migrations.RemoveField(model_name="organizationunit", name="unit_type"),
        migrations.RenameField(model_name="organizationunit", old_name="kind", new_name="unit_type"),
        migrations.AlterField(model_name="organizationunit", name="unit_type", field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="organization.organizationunittype")),
    ]
