from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0016_staff_invitation_last_sent")]
    operations = [
        migrations.CreateModel(
            name="PersonnelAcceptanceThrottle",
            fields=[
                ("key", models.CharField(max_length=64, primary_key=True, serialize=False)),
                ("attempts", models.PositiveIntegerField(default=0)),
                ("expires_at", models.DateTimeField(db_index=True)),
            ],
        ),
    ]
