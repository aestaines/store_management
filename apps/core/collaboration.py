from contextlib import ExitStack
"""Internal correspondence. Broadcasts grant delivery only, never tenant access."""
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q
from django.http import Http404, HttpResponse, JsonResponse
from django.utils.html import strip_tags
from html import unescape
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from apps.accounts.models import BusinessEntityMembership, BusinessEntityStaffMembership, User
from apps.stores.models import BusinessEntity
from apps.stores.business_workspace_session import selected_business_id
from . import chat_files, mail_content
from .entitlements import module_status
from .forms import BootstrapFormMixin
from .models import ChatAttachment, ChatParticipant, ChatPost, ChatReaction, Conversation, InternalMail, MailAttachment, MailDelivery
from .utils import listing_pagination

KEY = "aes.platform.collaboration"
AUDIENCES = (("owners", "All owners"), ("admins", "All business administrators"),
             ("leaders", "All owners and administrators"), ("everyone", "Everyone in active businesses"))


def memberships(audience="everyone"):
    active = dict(is_active=True, user__is_active=True, user__is_superuser=False, business_entity__is_active=True)
    leaders = BusinessEntityMembership.objects.filter(
        Q(role="administrator") | Q(role="owner", user_id=F("business_entity__primary_owner_id")), **active)
    if audience in ("owners", "admins"):
        leaders = leaders.filter(role="owner" if audience == "owners" else "administrator")
    yield leaders
    if audience == "everyone":
        yield BusinessEntityStaffMembership.objects.filter(lifecycle_status="active", **active)


def directory(business):
    leaders, staff = memberships()
    return User.objects.filter(
        Q(pk__in=leaders.filter(business_entity=business).values("user_id")) |
        Q(pk__in=staff.filter(business_entity=business).values("user_id"))
    ).order_by("first_name", "last_name", "username")


def businesses(user):
    leaders, staff = memberships()
    return BusinessEntity.objects.filter(
        Q(pk__in=leaders.filter(user=user).values("business_entity_id")) |
        Q(pk__in=staff.filter(user=user).values("business_entity_id"))
    ).order_by("registered_name", "pk")


class People(forms.ModelMultipleChoiceField):
    def label_from_instance(self, user):
        return f"{user.display_name} (@{user.username})"


RECIPIENTS = ("recipients", "cc", "bcc")


class Compose(BootstrapFormMixin, forms.Form):
    recipients = People(queryset=User.objects.none(), required=False, label="To")
    cc = People(queryset=User.objects.none(), required=False, label="Cc")
    bcc = People(queryset=User.objects.none(), required=False, label="Bcc")
    rich_body = forms.CharField(max_length=100000, required=False, widget=forms.HiddenInput)
    audience = forms.ChoiceField(choices=AUDIENCES)
    subject = forms.CharField(max_length=180, required=False)
    style = forms.ChoiceField(choices=(("letter", "Letter"), ("notice", "Announcement"), ("brief", "Compact")))
    body = forms.CharField(max_length=20000, required=False, widget=forms.Textarea(attrs={"rows": 9}))

    def __init__(self, *args, people, **kwargs):
        super().__init__(*args, **kwargs)
        if people is None:
            for name in RECIPIENTS:
                del self.fields[name]
        else:
            del self.fields["audience"]
            for name in RECIPIENTS:
                self.fields[name].queryset = people

    def clean(self):
        data = super().clean()
        seen = set()
        for field in RECIPIENTS:
            ids = {u.pk for u in data.get(field, ())}
            if seen & ids:
                self.add_error(field, "Choose each person only once across To, Cc and Bcc.")
            seen.update(ids)
        if data.get("rich_body"):
            clean = mail_content.sanitize(data["rich_body"])
            preview = unescape(strip_tags(clean)).strip()
            data["rich_body"] = clean if preview else ""
            if not preview:
                data["body"] = ""
            else:
                data["body"] = preview[:20000]
            if len(preview) > 20000:
                self.add_error("rich_body", "Use at most 20,000 characters.")
        if self.data.get("action") != "drafts":
            for name in ("recipients", "subject", "body"):
                if name in self.fields and not data.get(name):
                    self.add_error(name, "Required to queue or send.")
        return data


class NewChat(BootstrapFormMixin, forms.Form):
    title = forms.CharField(label="Group name", max_length=120, required=False,
                            help_text="Choose one person for a direct chat. Name groups of three or more.")
    recipients = People(queryset=User.objects.none(), widget=forms.CheckboxSelectMultiple)

    def clean(self):
        data = super().clean()
        if len(data.get("recipients", [])) > 1 and not data.get("title"):
            self.add_error("title", "Name this group.")
        return data


def location(business, folder, pk=None):
    base = reverse("core:messages", args=[business.pk if business else 0, folder])
    return base + (f"?item={pk}" if pk else "")


def compose(request, ctx, item, people, stack, *, source=None, mode=None):
    business = ctx["business"]
    mail = InternalMail(sender=request.user, business=business)
    initial = {}
    originals = []
    forwarded = []
    if source:
        initial = mail_content.quoted_message(source, mode)
        if mode == "reply":
            targets = (source.recipients.values("pk") if source.sender_id == request.user.pk
                       else [source.sender_id])
            initial["recipients"] = list(people.filter(pk__in=targets).values_list("pk", flat=True))
            ctx["missing_target"] = not initial["recipients"]
        else:
            originals = list(source.attachments.all())
            selected = set(request.POST.getlist("forward_file"))
            if selected - {str(f.pk) for f in originals}:
                raise PermissionDenied
            forwarded = [f for f in originals if request.method == "GET" or str(f.pk) in selected]
    if item:
        mail = get_object_or_404(InternalMail.objects.select_for_update(), pk=item, sender=request.user,
                                 business=business, folder__in=["drafts", "outbox"])
        initial = dict(subject=mail.subject, body=mail.body, style=mail.style, audience=mail.audience, rich_body=mail.rich_body)
        if business:
            for field in RECIPIENTS:
                initial[field] = list(getattr(mail, field).values_list("pk", flat=True))
    form = Compose(request.POST if request.method == "POST" else None, initial=initial, people=people)

    def display():
        fields = []
        if business:
            for name in RECIPIENTS:
                values = form[name].value() or []
                ids = [int(v) for v in values if str(v).isascii() and str(v).isdecimal() and len(str(v)) <= 18]
                fields.append((form[name], people.filter(pk__in=ids)))
        return render(request, "core/messages.html", {
            **ctx, "mode": mode, "originals": originals, "forwarded": forwarded,
            "form": form, "recipient_fields": fields, "accept": chat_files.ACCEPT,
            "files": mail.attachments.all() if mail.pk else [],
            "editor_html": mail_content.sanitize(str(form["rich_body"].value() or "")[:100000]),
        })

    if form.is_valid():
        try:
            removed, uploads = mail_content.validate_attachments(mail, request, forwarded)
            uploads.extend(mail_content.open_copies(forwarded, stack))
        except ValidationError as exc:
            form.add_error(None, exc)
            return display()
        action = request.POST.get("action")
        if action not in ("drafts", "outbox", "send"):
            raise Http404
        data = form.cleaned_data
        mail.subject, mail.body, mail.style = data["subject"], data["body"], data["style"]
        mail.rich_body = data["rich_body"]
        mail.audience = data.get("audience", "selected")
        mail.folder = "sent" if action == "send" else action
        if action == "send":
            if not business and request.POST.get("confirm") != "yes":
                form.add_error(None, "Confirm the platform audience before sending.")
                return display()
            targets = ({(business.pk, u.pk) for field in RECIPIENTS for u in data[field]} if business else
                       {pair for qs in memberships(mail.audience)
                        for pair in qs.values_list("business_entity_id", "user_id")})
            if not targets:
                form.add_error(None, "This audience has no active recipients.")
                return display()
            mail.sent_at = timezone.now()
        mail.save()
        if business:
            for field in RECIPIENTS:
                getattr(mail, field).set(data[field])
        if action == "send":
            MailDelivery.objects.bulk_create([
                MailDelivery(mail=mail, business_id=b, recipient_id=u) for b, u in targets
            ], batch_size=500)
        mail_content.save_attachments(mail, removed, uploads)
        messages.success(request, {"sent": "Message sent.", "drafts": "Draft saved.",
                                   "outbox": "Queued. Open Outbox to review and send."}[mail.folder])
        return redirect(location(business, mail.folder))
    return display()


REACTIONS = ("👍", "❤️", "😂", "😮", "😢", "😡", "🎉", "🙏")
EMOJI = REACTIONS + tuple("😀😄😁😊😍🥰😘😎🤣😅🤔😬😭🥹🙌👏🤝👋👌💪💯✅❌🔥⭐💡📣📌📦☕")


@login_required
@never_cache
@require_http_methods(["GET", "HEAD"])
def chat_file(request, pk):
    if request.user.is_superuser or pk >= 2**63:
        raise Http404
    selected = selected_business_id(request)
    allowed = businesses(request.user)
    if selected is not None:
        allowed = allowed.filter(pk=selected)
    attachment = get_object_or_404(ChatAttachment.objects.select_related("post__room"),
                                   pk=pk, post__room__members=request.user,
                                   post__room__business__in=allowed)
    if not module_status(business_id=attachment.post.room.business_id, key=KEY).ready:
        raise PermissionDenied
    return chat_files.serve(request, attachment)


def react(request, room):
    emoji = request.POST.get("emoji")
    value = request.POST.get("post", "")
    if emoji not in REACTIONS or not value.isascii() or not value.isdecimal() or len(value) > 18:
        raise Http404
    post = get_object_or_404(room.posts.select_for_update(), pk=value)
    reaction, created = ChatReaction.objects.get_or_create(post=post, user=request.user, defaults={"emoji": emoji})
    if not created:
        if reaction.emoji == emoji:
            reaction.delete()
        else:
            reaction.emoji = emoji
            reaction.save(update_fields=["emoji"])
    if request.headers.get("X-Chat") == "react":
        return HttpResponse(status=204)
    return redirect(request.get_full_path())


def chat(request, ctx, item, people):
    user, business = request.user, ctx["business"]
    if ctx["folder"] == "new-chat":
        form = NewChat(request.POST if request.method == "POST" else None)
        form.fields["recipients"].queryset = people
        if form.is_valid():
            members = [user, *form.cleaned_data["recipients"]]
            if len(members) == 2:
                pair = "-".join(map(str, sorted(u.pk for u in members)))
                room, created = Conversation.objects.get_or_create(business=business, direct_pair=pair)
            else:
                room = Conversation.objects.create(business=business, title=form.cleaned_data["title"])
                created = True
            if created:
                room.members.add(*members)
            return redirect(location(business, "chat", room.pk))
        return render(request, "core/messages.html", {**ctx, "form": form})
    rooms = member_rooms(user, business).prefetch_related("room__members")
    if not item:
        return render(request, "core/messages.html", {**ctx, **listing_pagination(request, rooms)})
    member = get_object_or_404(rooms, room_id=item)
    room = member.room
    ctx.update(accept=chat_files.ACCEPT, emoji_choices=EMOJI, reaction_choices=REACTIONS)
    action = request.POST.get("action") if request.method == "POST" else None
    if request.method == "POST":
        if action in ("post", "react") and room.direct_pair and not people.filter(pk__in=room.members.values("pk")).exists():
            raise PermissionDenied
        if action == "react":
            return react(request, room)
        if action == "post":
            body = request.POST.get("body", "").strip()
            try:
                uploads = chat_files.validate_files(request.FILES.getlist("attachments"))
                if len(body) > 4000 or not (body or uploads):
                    raise ValidationError("Write a message up to 4,000 characters or attach a file.")
            except ValidationError as exc:
                ctx.update(chat_error=exc.messages[0], draft=body[:4000])
            else:
                post = ChatPost.objects.create(room=room, author=user, body=body)
                room.save(update_fields=["updated_at"])
                chat_files.store_files(post, uploads)
                return redirect(location(business, "chat", item))
        elif action != "seen":
            raise Http404
    history = room.posts.select_related("author").prefetch_related("attachments", "reactions").order_by("-pk")
    before = request.GET.get("before", "")
    if before:
        if not before.isascii() or not before.isdecimal() or len(before) > 18 or request.method != "GET":
            raise Http404
        history = history.filter(pk__lt=int(before))
    posts = list(history[:101])
    if len(posts) > 100:
        posts.pop()
        ctx["older"] = posts[-1].pk
    ctx["historical"] = bool(before)
    for post in posts:
        post.counts = {}
        for reaction in post.reactions.all():
            post.counts[reaction.emoji] = post.counts.get(reaction.emoji, 0) + 1
            if reaction.user_id == user.pk:
                post.mine = reaction.emoji
    if posts and action == "seen":
        ChatParticipant.objects.filter(pk=member.pk, last_seen__lt=posts[0].pk).update(last_seen=posts[0].pk)
    ctx.update(room=room, posts=reversed(posts))
    return render(request, "core/chat_posts.html" if action == "seen" else "core/messages.html", ctx)


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def workspace(request, business_id=None, folder="inbox"):
    user = request.user
    if business_id is not None and business_id >= 2**63:
        raise Http404
    selected = selected_business_id(request)
    if selected is not None:
        if business_id is None and request.method == "GET":
            return redirect("core:messages", selected, "inbox")
        if business_id != selected:
            raise PermissionDenied("Switch businesses in the workspace first.")
    if business_id is None:
        if user.is_superuser:
            return redirect(location(None, "compose"))
        return render(request, "core/messages.html", {"businesses": businesses(user)})
    if user.is_superuser != (business_id == 0):
        raise PermissionDenied
    business = get_object_or_404(businesses(user), pk=business_id) if business_id else None
    enabled = business and module_status(business_id=business.pk, key=KEY).ready
    if business and not enabled and folder not in ("inbox", "attachment"):
        raise PermissionDenied
    ctx = dict(business=business, enabled=enabled, folder=folder, scope=business_id,
               fixed_mailbox=selected is not None)
    value = request.GET.get("item", "")
    if value and (not value.isascii() or not value.isdecimal() or len(value) > 18):
        raise Http404
    item = int(value) if value else None
    people = directory(business).exclude(pk=user.pk) if business else None
    if folder == "people" and enabled and request.method == "GET":
        query = request.GET.get("q", "").strip()[:100]
        if len(query) < 2:
            return JsonResponse({"results": []})
        results = people.filter(Q(username__icontains=query) | Q(first_name__icontains=query)
                                | Q(last_name__icontains=query))[:12]
        return JsonResponse({"results": [{"id": str(person.pk), "label": f"{person.display_name} (@{person.username})"}
                                         for person in results]})
    if folder == "attachment" and item and request.method == "GET":
        allowed = Q(mail__sender=user, mail__business=business) if enabled or not business else Q(pk__in=[])
        if business:
            allowed |= Q(mail_id__in=inbox_rows(user, business, enabled).values("mail_id"))
        return mail_content.download(get_object_or_404(MailAttachment, allowed, pk=item))
    if folder in ("compose", "reply", "forward"):
        source = mode = None
        if folder != "compose":
            if not enabled or not item:
                raise Http404
            # Repeat authorization on POST, including when saving drafts.
            source = get_object_or_404(
                InternalMail.objects.select_related("sender").filter(
                    Q(sender=user) | Q(deliveries__recipient=user, deliveries__business=business)
                ).distinct(), pk=item, business=business, folder="sent",
            )
            mode, item = folder, None
            ctx["folder"] = "compose"
        with ExitStack() as stack:
            return compose(request, ctx, item, people, stack, source=source, mode=mode)
    if enabled and folder in ("chat", "new-chat"):
        return chat(request, ctx, item, people)
    if folder == "inbox" and business:
        rows = inbox_rows(user, business, enabled)
        if item:
            delivery = get_object_or_404(rows, pk=item)
            if request.method == "POST":
                delivery.read_at = None if request.POST.get("action") == "unread" else timezone.now()
                delivery.save(update_fields=["read_at"])
                if not delivery.read_at:
                    return redirect(location(business, "inbox"))
            ctx.update(mail=delivery.mail, delivery=delivery)
    elif folder in ("drafts", "outbox", "sent"):
        rows = InternalMail.objects.filter(sender=user, business=business, folder=folder).order_by("-updated_at", "-pk")
        if item and folder == "sent":
            ctx["mail"] = get_object_or_404(rows, pk=item)
    else:
        raise Http404
    if ctx.get("mail"):
        ctx["formatted_mail"] = mail_content.sanitize(ctx["mail"].rich_body)
    return render(request, "core/messages.html", {**ctx, **listing_pagination(request, rows)})


def inbox_rows(user, business, enabled):
    rows = MailDelivery.objects.filter(
        recipient=user, business=business, mail__folder="sent",
    ).select_related("mail__sender").order_by("-mail__sent_at", "-pk")
    if enabled:
        return rows.filter(Q(mail__business=None) | Q(mail__business=business))
    return rows.filter(mail__business=None)


def member_rooms(user, business):
    unseen = ChatPost.objects.filter(
        room_id=OuterRef("room_id"), pk__gt=OuterRef("last_seen"),
    ).exclude(author=user)
    return ChatParticipant.objects.filter(
        room__business=business, user=user,
    ).select_related("room").annotate(unread=Exists(unseen)).order_by("-room__updated_at", "-pk")


def communication_shortcuts(user, branch, business_id=None):
    """Use the open mailbox or workspace. Never combine businesses in a preview."""
    if user.is_superuser or not user.is_active:
        return {}
    allowed = businesses(user)
    scope = business_id or getattr(branch, "business_entity_id", None)
    if scope:
        business = allowed.filter(pk=scope).first()
    else:
        options = list(allowed[:2])
        if len(options) > 1:
            return {"choose": True}
        business = options[0] if options else None
    if not business:
        return {}
    enabled = module_status(business_id=business.pk, key=KEY).ready
    unread = inbox_rows(user, business, enabled).filter(read_at=None)
    result = {"business": business, "enabled": enabled, "mail_count": unread.count()}
    if result["mail_count"]:
        result["deliveries"] = list(unread[:3])
    if enabled:
        rooms = member_rooms(user, business).filter(unread=True)
        result["chat_count"] = rooms.count()
        if result["chat_count"]:
            result["rooms"] = list(rooms[:3].prefetch_related("room__members"))
    return result
