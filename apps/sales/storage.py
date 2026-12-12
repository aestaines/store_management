
from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class PrivatePaymentProofStorage(FileSystemStorage):
    """
    Stores payment proof images outside publicly served media storage.
    """

    def __init__(self):
        super().__init__(
            location=settings.PRIVATE_PAYMENT_PROOF_ROOT,
            base_url="/private-payment-proof-files/",
        )

    def url(self, name):
        raise ValueError(
            "Private payment proof files cannot be accessed through a public URL."
        )
