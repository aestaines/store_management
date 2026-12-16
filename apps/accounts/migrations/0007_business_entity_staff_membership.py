import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0006_business_membership_role_constraint"), ("stores", "0013_business_entity_primary_owner")]
    operations = [
        migrations.CreateModel(
            name="BusinessEntityStaffMembership",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("role", models.CharField(max_length=40, choices=[["Store Manager","Store Manager"],["Cashier","Cashier"],["Inventory Staff","Inventory Staff"],["Purchasing Staff","Purchasing Staff"],["Accountant / Finance Staff","Accountant / Finance Staff"]])),
                ("is_active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("business_entity", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="staff_memberships", to="stores.businessentity")),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="staff_memberships", to=settings.AUTH_USER_MODEL)),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="created_staff_memberships", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=["business_entity", "user"], name="uniq_business_staff_member"),
                    models.CheckConstraint(condition=models.Q(role__in=["Store Manager","Cashier","Inventory Staff","Purchasing Staff","Accountant / Finance Staff"]), name="biz_staff_valid_role"),
                ],
                "indexes": [
                    models.Index(fields=["user", "is_active"], name="biz_staff_user_active_idx"),
                    models.Index(fields=["business_entity", "is_active"], name="biz_staff_entity_active_idx"),
                ],
            },
        ),
    ]
