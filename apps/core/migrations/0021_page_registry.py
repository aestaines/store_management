import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0020_resource_capability")]

    operations = [
        migrations.CreateModel(
            name="RegisteredPage",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("key", models.CharField(max_length=120, primary_key=True, serialize=False)),
                ("label", models.CharField(max_length=120)),
                ("is_active", models.BooleanField(default=False)),
                ("module", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                                            related_name="pages", to="core.registeredmodule")),
            ],
            options={"default_permissions": (), "ordering": ("key",)},
        ),
        migrations.CreateModel(
            name="PageRoute",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("route_name", models.CharField(max_length=150)),
                ("slug", models.CharField(blank=True, default="", max_length=100)),
                ("page", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                                          related_name="routes", to="core.registeredpage")),
            ],
            options={
                "default_permissions": (),
                "constraints": [
                    models.UniqueConstraint(fields=("route_name", "slug"), name="core_page_route_selector"),
                    models.CheckConstraint(condition=~models.Q(route_name=""), name="core_page_route_nonempty"),
                ],
            },
        ),
    ]
