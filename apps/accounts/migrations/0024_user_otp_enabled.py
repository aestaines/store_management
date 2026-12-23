from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0023_remove_businessentitystaffmembership_biz_staff_valid_role_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="otp_enabled",
            field=models.BooleanField(default=False, help_text="Require email OTP at login when optional."),
        ),
    ]
