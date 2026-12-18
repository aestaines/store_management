from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0014_personnel_invitation")]
    operations = [
        migrations.AddField(
            model_name="businessentitystaffmembership",
            name="restricted_login",
            field=models.BooleanField(default=False, editable=False),
        ),
    ]
