from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("organization", "0001_initial")]
    operations = [
        migrations.CreateModel(name="ReportingRelationship", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("created_at", models.DateTimeField(auto_now_add=True)),
            ("updated_at", models.DateTimeField(auto_now=True)),
            ("membership", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="reporting_relationship", to="accounts.businessentitystaffmembership")),
            ("supervisor", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="direct_reports", to="accounts.businessentitystaffmembership")),
        ]),
    ]
