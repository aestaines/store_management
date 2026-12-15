# Private supporting evidence for taxpayer and branch registration records.
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import apps.stores.models
import apps.stores.storage


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("stores", "0011_regulatory_approval"),
    ]

    operations = [
        migrations.CreateModel(
            name="RegistrationDocument",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("file", models.FileField(
                    max_length=500,
                    storage=apps.stores.storage.PrivateRegistrationDocumentStorage(),
                    upload_to=apps.stores.models.registration_document_upload_to,
                )),
                ("business_entity", models.OneToOneField(
                    blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                    related_name="registration_document", to="stores.businessentity",
                )),
                ("store", models.OneToOneField(
                    blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                    related_name="registration_document", to="stores.store",
                )),
                ("uploaded_by", models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name="uploaded_registration_documents", to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(
                        condition=(
                            models.Q(("business_entity__isnull", False), ("store__isnull", True))
                            | models.Q(("business_entity__isnull", True), ("store__isnull", False))
                        ),
                        name="registration_document_one_owner",
                    ),
                ],
            },
        ),
    ]
