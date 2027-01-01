from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("stores", "0016_owneroperatingbranch")]

    operations = [
        migrations.AddField("posterminal", "printer_label", models.CharField("Printer name (reference only)", max_length=120, blank=True)),
        migrations.AddField("posterminal", "receipt_format", models.CharField("Paper and receipt width", max_length=8, default="roll80", choices=[
                ("a4_80", "A4 · 80 mm receipt"), ("a4_58", "A4 · 58 mm receipt"),
                ("roll80", "80 mm roll"), ("roll58", "58 mm roll"),
            ])),
        migrations.AddField("posterminal", "receipt_copies", models.PositiveSmallIntegerField(default=1, choices=[(1, "1 copy"), (2, "2 copies"), (3, "3 copies")])),
        migrations.AddField("posterminal", "auto_print", models.BooleanField("Print automatically after checkout", default=True)),
        migrations.AddField("posterminal", "receipt_preview", models.BooleanField("Show receipt preview in POS", default=False)),
        migrations.AddField("posterminal", "simulate_drawer", models.BooleanField("Show simulated drawer for cash payments", default=True)),
    ]
