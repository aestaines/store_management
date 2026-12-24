from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0026_otpratelimit")]

    operations = [
        migrations.AddField(
            model_name="otpchallenge",
            name="delivery_started_at",
            field=models.DateTimeField(null=True, blank=True),
        ),
    ]
