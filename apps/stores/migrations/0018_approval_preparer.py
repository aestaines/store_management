from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("stores", "0017_terminal_printing")]

    operations = [
        migrations.AddField("regulatoryapproval", "prepared_by", models.ForeignKey(
            "accounts.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")),
    ]
