import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0024_user_otp_enabled")]

    operations = [
        migrations.CreateModel(
            name="OTPChallenge",
            fields=[
                ("id", models.CharField(editable=False, max_length=43, primary_key=True, serialize=False)),
                ("code_digest", models.CharField(editable=False, max_length=64)),
                ("session_binding_digest", models.CharField(editable=False, max_length=64)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("expires_at", models.DateTimeField(db_index=True)),
                ("resend_after", models.DateTimeField()),
                ("failed_attempts", models.PositiveSmallIntegerField(default=0)),
                ("delivered_at", models.DateTimeField(blank=True, null=True)),
                ("consumed_at", models.DateTimeField(blank=True, null=True)),
                ("invalidated_at", models.DateTimeField(blank=True, null=True)),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="otp_challenges", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "default_permissions": (),
                "indexes": [models.Index(fields=["user", "created_at"], name="otp_user_created_idx")],
                "constraints": [
                    models.CheckConstraint(condition=models.Q(failed_attempts__lte=5), name="otp_attempts_max_five"),
                    models.CheckConstraint(condition=models.Q(consumed_at__isnull=True) | models.Q(invalidated_at__isnull=True), name="otp_terminal_state_exclusive"),
                ],
            },
        ),
    ]
