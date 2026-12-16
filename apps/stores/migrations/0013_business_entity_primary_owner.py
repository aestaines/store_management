from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("stores", "0012_registration_document"),
    ]

    operations = [
        migrations.AddField(
            model_name="businessentity",
            name="primary_owner",
            field=models.ForeignKey(
                blank=True,
                help_text="The designated primary owner. Existing businesses remain unassigned until ownership is explicitly established.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="owned_business_entities",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
    ]
