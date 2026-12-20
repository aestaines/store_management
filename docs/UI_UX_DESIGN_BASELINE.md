# AESBizNiz ERP UI/UX design baseline

Status: proposed designs, not implemented screens. PR 98 chat media manually accepted by owner. Issues #99 and #100 track pending implementation.

## Required documentation per development batch
Record screen purpose, roles and tenant scope, desktop/mobile wireframes, fields and validation, navigation and user flows, empty/loading/error/permission states, accessibility, theme behavior, implementation references, test checklist, and acceptance status. Keep proposed and implemented designs distinct. Capture actual screenshots after implementation (synthetic data only), record owner feedback and revisions, and maintain user-manual instructions. Link each document from the associated issue/PR. Use existing shared components and all five palettes, light/dark/system modes. No private tenant data in screenshots.

## SUB-01 — Subscription presentation (#100)
Admin wireframe:
```
Create/Edit subscription plan
[Code: pos_pro] [Display name: POS Professional]
[Marketing description........................]
[Price] [Billing cycle] [Display order]
[Marketing label] [Featured] [Public] [Active]
[Included modules]                  [Save]
```
Public card: display name, description, actual configured price/cycle, actual entitled modules, optional marketing label, registration CTA. Never advertise unavailable modules as included. Existing public visibility is reused. Preserve plan code, ID, version and subscriptions; backfill humanized names. Examples are illustrative, not approved prices. Validate plain text and escape output. Test migration, edit, visibility, ordering, registration, mobile and themes.

## COM-03 — Navbar shortcuts (#99)
```
[Menu] [Workspace] ... [Mail •] [Chat •] [Bell •] [Theme] [Profile]
Mail popover: unread count | recent messages with business label | Inbox | Compose
Chat popover: unread conversations | recent rooms with business label | All chats | New chat
```
Reuse notification popover style; compact responsive icons; accessible labels and keyboard navigation. Filter every count and preview by active membership and entitlement, preserving platform announcement access. Platform administrator has no private tenant chat access. Test multi-business, revoked membership, suspended module, empty states and mobile.

## COM-04 — Internal mail composer (#99)
```
New message
To [Search people...] [Selected person x]  [CC/BCC]
Subject [...................................]
[Font] [Bold] [Italic] [Color] [Lists] [Link] [Image]
[Rich text editor...........................]
[Attachment chips x] [Attach] [Save draft] [Queue] [Send]
```
Search only authorized business directory; no full recipient list by default. Server-side recipient validation, HTML sanitization, private attachment authorization, draft preservation, responsive editor. Inbox/drafts/sent/outbox. Evaluate editor dependency and licensing before selection.

## COM-05 — Business announcements
Owner/admin compose with audience selection, confirmation, optional scheduling/pinning/acknowledgment (proposed). Business-wide or authorized scoped recipients only. Platform broadcast remains separate. Show delivery status and audit events.

## COM-06 — Chat interactions
Existing accepted media/reaction baseline: direct/group chat, emoji, file preview, private download, mobile. Proposed improvements: recipient search, mentions, replies and richer interaction states; verify scope before coding. Production malware scanning and retention remain outstanding.

## CAL-01/02/03 — Corporate calendar
```
[Today] [<] [>] [Month/year] [Month | Week | Day | Agenda] [Create]
[Mini calendar] | [Calendar grid / event blocks]
[My calendars]  | [Event details popover]
```
Event form: title, date/time, timezone, all-day, location/link, description, visibility, attendees, reminders, recurrence and attachments as phased features. Personal/business/branch/department calendars subject to permissions; invitations/RSVP and ERP integrations later. Evaluate calendar library and licensing. Test timezones, recurrence, access, mobile, theme and keyboard navigation. No external calendar synchronization assumed.

## Acceptance gate
For each implementation PR: link design, record deviations, automated tests and manual acceptance checklist. After user acceptance, update actual screenshots and user instructions. This baseline is a proposal record, not evidence of implementation.
