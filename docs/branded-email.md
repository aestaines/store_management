# Branded transactional email

AESBizNiz Technologies uses a reusable HTML layout and a plain-text alternative. Personnel and administrator invitations retain their separate private codes, existing expiration and acceptance rules. Password recovery uses Django reset tokens and the same destination in both formats.

## Manual acceptance

- Send a personnel invitation and an administrator invitation to controlled test inboxes. Verify branding, business context where supplied, private code, expiration, button and fallback URL.
- Request password recovery for an active test account. Verify both formats and complete the reset; confirm the old password fails.
- Verify desktop and mobile Gmail/Outlook rendering and plain-text fallback. Never include real codes or reset links in screenshots or issue reports.
- Verify failed SMTP delivery retains existing error handling.

Ownership transfer and other future notifications should reuse the layout when their workflows are implemented. Email rendering is independent of personal appearance preferences.
