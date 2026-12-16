from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0005_business_entity_membership"),
    ]

    operations = [
        migrations.AddConstraint(
            model_name="businessentitymembership",
            constraint=models.CheckConstraint(
                condition=models.Q(role__in=["owner", "administrator"]),
                name="biz_member_valid_role",
            ),
        ),
    ]
