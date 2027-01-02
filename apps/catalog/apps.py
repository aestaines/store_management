from django.apps import AppConfig


class CatalogConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.catalog"
    label = "catalog"
    verbose_name = "Catalog"

    def ready(self):
        from django.db.models.signals import post_delete
        from .models import Product
        from .marketing_video import remove_after_commit

        def clean_video(sender, instance, using, **kwargs):
            remove_after_commit(instance.marketing_video_key, using=using)

        post_delete.connect(clean_video, sender=Product, weak=False,
                            dispatch_uid="catalog.clean_product_marketing_video")
