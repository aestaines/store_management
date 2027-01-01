"""Short-lived authorizations for the local agent. Never send the profile key to the POS."""
import hmac
import re
import time

from django.utils.crypto import salted_hmac


def profile_key(profile_id):
    return salted_hmac("aesbizniz.drawer.v1", str(profile_id), algorithm="sha256").digest()


def issue_ticket(printer, job, session):
    if not isinstance(session, str) or not re.fullmatch("[0-9a-f]{32}", session):
        return None
    profile, pin = printer["profile_id"], printer["drawer_pin"]
    issued = int(time.time())
    message = f"drawer:{profile}:{pin}:{session}:{job}:{issued}".encode()
    return {"issued": issued, "signature": hmac.digest(profile_key(profile), message, "sha256").hex()}
