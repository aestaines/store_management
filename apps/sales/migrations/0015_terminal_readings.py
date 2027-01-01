from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("sales", "0014_cashrefund")]
    operations = [
        migrations.CreateModel(
            name="TerminalReading",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("kind", models.CharField(max_length=1)),
                ("sequence", models.PositiveIntegerField()),
                ("snapshot", models.JSONField()),
                ("business", models.ForeignKey(on_delete=models.PROTECT, to="stores.businessentity")),
                ("operator", models.ForeignKey(on_delete=models.PROTECT, to=settings.AUTH_USER_MODEL)),
                ("store", models.ForeignKey(on_delete=models.PROTECT, to="stores.store")),
                ("terminal", models.ForeignKey(on_delete=models.PROTECT, to="stores.posterminal")),
            ],
            options={"constraints": [models.UniqueConstraint(fields=("terminal", "kind", "sequence"),
                                                               name="terminal_reading_seq")]},
        ),
        migrations.AddField(model_name="cashiershift", name="z_reading",
                            field=models.ForeignKey(null=True, on_delete=models.PROTECT,
                                                    related_name="shifts", to="sales.terminalreading")),
    ]
