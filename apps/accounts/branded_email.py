"""Shared transactional email presentation; credentials remain caller-managed."""
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string


def send_branded_email(subject, message, recipient, *, action_url=None, action_label="Continue"):
    context = {"heading": subject, "message": message, "action_url": action_url,
               "action_label": action_label}
    email = EmailMultiAlternatives(subject, message, None, [recipient])
    email.attach_alternative(render_to_string("accounts/email/branded.html", context), "text/html")
    return email.send()
