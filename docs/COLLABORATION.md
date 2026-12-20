# Collaboration

This is the first business communication release in the Collaboration section of the product roadmap. It follows the identity, membership, notifications and subscription foundation. Existing billing and account email continue independently.

## Enable and verify

1. Run `python manage.py migrate` and `python manage.py sync_module_registry --apply`. The migration adds internal correspondence tables. Registry synchronization updates installed module definitions. Review any intentionally suspended deployment entries before applying it.
2. Under Subscriptions, include **Mail and chat** (`aes.platform.collaboration`) in the intended plan revision and assign it to a test business. Existing plans retain their previous selections. The proposed Gold packaging and optional add-on remain commercial decisions.
3. Sign in as an active owner, administrator or active personnel member. Open **Business → Mail and chat** and choose the business. Switching branches does not switch these conversations. Only activated personnel with valid login scope can use the personnel workspace.
4. Search for two colleagues. Format selected text with bold, italic or underline. Select Letter, Announcement or Compact. Save to Drafts, reopen and move to Outbox. The outbox is a manual queue. The sender must open the item and choose Send now. Check Sent and verify both recipients received separate inbox copies. Mark one unread and confirm the other is unaffected. All delivery stays inside the platform.
5. Select one colleague to create a direct chat. Select two or more and give the group a name to start a group conversation. The live view refreshes every five seconds while visible. Open Older messages for earlier history. Confirm that nonparticipants cannot enter, including the owner. Remove membership and verify the next refresh closes access.
6. A platform administrator can compose announcements for owners, administrators, both, or everyone in active businesses. Check the audience confirmation before sending. Each qualifying business membership receives a copy, even without a collaboration subscription. The platform has no private chat or mailbox inspection privilege. Use synthetic users in an isolated environment for broadcast tests.

No external SMTP delivery, background mail worker or WebSocket service is needed. Mail attachments, mentions, branch channels, moderation tools, configurable retention and transaction links remain future work. Broad announcements currently deliver in a single transaction. Load-test audience size before large deployments.

## Chat media and reactions

- Use the paperclip to select documents or media. Use the picture button for photos and videos, paste an image, or drop files on the composer. Remove unwanted previews before sending. Captions are optional.
- Each message accepts up to five files totaling 25 MB. Each photo or document can be up to 10 MB. Images support JPEG, PNG, GIF and WebP up to 16 megapixels. Documents support PDF, Word, Excel, UTF-8 text and CSV. Videos support MP4 and MOV. Playback depends on browser codec support. Download is available separately.
- Use the smile button in the composer to insert emoji. Use the smile beside a message to react. Picking another reaction replaces yours. Picking the same one again removes it.
- Run `python manage.py migrate`. Keep `PRIVATE_CHAT_ROOT` outside the public media directory, writable by the app, persistent across deployments, backed up and shared by all app instances. Allow multipart requests slightly larger than 25 MB at the proxy. Each download and video range request requires current participant, membership and module access.
- Upload checks cover formats and sizes. They do not scan for malware or transcode video. Files retain their original metadata. Plan storage monitoring, retention and scanning before broad rollout.

## Master data lifecycle

An active dependency prevents retirement until it is resolved. Protected historical links can continue to prevent deletion after retirement. Access revocation, security suspension, cancellations and regulatory revocation keep their own controls. A departing employee must still be able to lose access immediately.

| Record | Example blocker |
| --- | --- |
| Job position, unit, unit type | Current personnel assignment, active child unit or active unit of that type |
| Business, branch, POS terminal | Active branches, assignments, locations, regulatory approvals, active invoice series or unexpired lease |
| Location, product, variant | Stock, reservations, open counts or purchase orders |
| Category, subcategory, brand, unit | Active products, active subcategories or unit conversions |
| Supplier, customer | Open purchase orders, supplier balance or held customer sales |
| Promotion | Sales history prevents permanent removal |

The default warehouse must be replaced or its default designation cleared before retirement. The default product variant follows its parent. Product deletion also checks the existing history rules. To extend the policy, register the relevant relationships in `apps/core/lifecycle.py`, use the same check for buttons and write paths, and test bypass attempts with direct requests, bulk edits and imports. This is application validation. Direct SQL and arbitrary ORM updates bypass form and view checks.
