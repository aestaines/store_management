from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0027_otpchallenge_delivery_started_at")]

    operations = [
        migrations.AddField(
            model_name="otpchallenge",
            name="credential_digest",
            field=models.CharField(default="", editable=False, max_length=64),
        ),
    ]
