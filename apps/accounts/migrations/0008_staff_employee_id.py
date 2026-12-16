from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0007_business_entity_staff_membership")]
    operations = [
        migrations.AddField(
            model_name="businessentitystaffmembership",
            name="employee_id",
            field=models.CharField(max_length=50, null=True, blank=True),
        ),
        migrations.AddConstraint(
            model_name="businessentitystaffmembership",
            constraint=models.UniqueConstraint(fields=["business_entity", "employee_id"], name="uniq_business_employee_id"),
        ),
    ]
