from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0013_rich_mail")]
    operations = [
        migrations.AddField(model_name="branchroleassignment", name="approval",
                            field=models.JSONField(default=dict, blank=True)),
    ]
