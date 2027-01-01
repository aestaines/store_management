from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0025_otpchallenge")]

    operations = [
        migrations.CreateModel(
            name="OTPRateLimit",
            fields=[
                ("key", models.CharField(editable=False, max_length=64, primary_key=True, serialize=False)),
                ("window_started_at", models.DateTimeField()),
                ("expires_at", models.DateTimeField(db_index=True)),
                ("count", models.PositiveIntegerField(default=0)),
            ],
            options={"default_permissions": ()},
        ),
    ]
