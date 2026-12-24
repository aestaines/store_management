from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0028_otpchallenge_credential_digest")]

    operations = [
        migrations.AddField(
            model_name="otpchallenge",
            name="purpose",
            field=models.CharField(
                max_length=16,
                choices=[("login", "Sign-in"), ("disable_otp", "Disable OTP")],
                default="login",
                editable=False,
            ),
        ),
    ]
