from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    initial = True
    dependencies = [("accounts", "0022_personnel_import_history"), ("stores", "0013_business_entity_primary_owner")]
    operations = [
        migrations.CreateModel(name="OrganizationUnit", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("created_at", models.DateTimeField(auto_now_add=True)), ("updated_at", models.DateTimeField(auto_now=True)),
            ("code", models.SlugField(max_length=50)), ("name", models.CharField(max_length=150)),
            ("unit_type", models.CharField(max_length=60)), ("is_active", models.BooleanField(default=True)),
            ("business_entity", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="stores.businessentity")),
            ("parent", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to="organization.organizationunit")),
        ], options={"constraints": [models.UniqueConstraint(fields=("business_entity", "code"), name="org_unit_business_code")]}),
        migrations.CreateModel(name="JobPosition", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("created_at", models.DateTimeField(auto_now_add=True)), ("updated_at", models.DateTimeField(auto_now=True)),
            ("code", models.SlugField(max_length=50)), ("title", models.CharField(max_length=150)),
            ("is_active", models.BooleanField(default=True)),
            ("business_entity", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="stores.businessentity")),
        ], options={"constraints": [models.UniqueConstraint(fields=("business_entity", "code"), name="org_position_business_code")]}),
        migrations.CreateModel(name="PersonnelPositionAssignment", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("created_at", models.DateTimeField(auto_now_add=True)), ("updated_at", models.DateTimeField(auto_now=True)),
            ("membership", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="accounts.businessentitystaffmembership")),
            ("position", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="organization.jobposition")),
            ("unit", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to="organization.organizationunit")),
        ], options={"constraints": [models.UniqueConstraint(fields=("membership",), name="org_current_position_member")]}),
    ]
