from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class PrivateRegistrationDocumentStorage(FileSystemStorage):
    """Stores registration evidence outside publicly served media storage."""

    def __init__(self):
        super().__init__(
            location=settings.PRIVATE_REGISTRATION_DOCUMENT_ROOT,
            base_url="/private-registration-document-files/",
        )

    def url(self, name):
        raise ValueError(
            "Private registration documents cannot be accessed through a public URL."
        )
