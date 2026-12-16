from itertools import islice

from django.db import migrations, models
import django.db.models.deletion


def copy_legacy_store_assignments(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    UserStoreAssignment = apps.get_model("accounts", "UserStoreAssignment")
    database = schema_editor.connection.alias
    batch_size = 1000
    legacy_assignments = (
        UserStoreAssignment(user_id=user_id, store_id=store_id, is_active=True)
        for user_id, store_id in User.objects.using(database)
        .exclude(store_id__isnull=True)
        .values_list("pk", "store_id")
        .iterator(chunk_size=batch_size)
    )

    while batch := list(islice(legacy_assignments, batch_size)):
        UserStoreAssignment.objects.using(database).bulk_create(
            batch,
            batch_size=batch_size,
            ignore_conflicts=True,
        )


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0003_alter_access_invoice_permissions"),
    ]

    operations = [
        migrations.CreateModel(
            name="UserStoreAssignment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("is_active", models.BooleanField(default=True, help_text="Inactive assignments do not grant operational access.")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("store", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="user_assignments", to="stores.store")),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="store_assignments", to="accounts.user")),
            ],
            options={
                "ordering": ["store__name", "store_id"],
            },
        ),
        migrations.AddConstraint(
            model_name="userstoreassignment",
            constraint=models.UniqueConstraint(fields=("user", "store"), name="uniq_user_store_assignment"),
        ),
        migrations.AddIndex(
            model_name="userstoreassignment",
            index=models.Index(fields=["user", "is_active"], name="user_store_active_idx"),
        ),
        migrations.AddIndex(
            model_name="userstoreassignment",
            index=models.Index(fields=["store", "is_active"], name="store_user_active_idx"),
        ),
        migrations.RunPython(copy_legacy_store_assignments, migrations.RunPython.noop),
    ]
