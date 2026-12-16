import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("accounts", "0004_userstoreassignment"),
        ("stores", "0013_business_entity_primary_owner"),
    ]

    operations = [
        migrations.CreateModel(
            name="BusinessEntityMembership",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("role", models.CharField(
                    choices=[("owner", "Owner"), ("administrator", "Administrator")],
                    max_length=20,
                )),
                ("is_active", models.BooleanField(
                    default=True,
                    help_text="Inactive memberships do not grant business administration access.",
                )),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("business_entity", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="memberships",
                    to="stores.businessentity",
                )),
                ("user", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="business_memberships",
                    to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={
                "ordering": ["business_entity__registered_name", "user__username"],
            },
        ),
        migrations.AddConstraint(
            model_name="businessentitymembership",
            constraint=models.UniqueConstraint(
                fields=("business_entity", "user"),
                name="uniq_business_entity_member",
            ),
        ),
        migrations.AddIndex(
            model_name="businessentitymembership",
            index=models.Index(fields=["user", "is_active"], name="biz_member_user_active_idx"),
        ),
        migrations.AddIndex(
            model_name="businessentitymembership",
            index=models.Index(fields=["business_entity", "is_active"], name="biz_member_entity_active_idx"),
        ),
    ]
