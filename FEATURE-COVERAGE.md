# Ivory Bridal studio release — 1.6.0

The existing public demonstration at https://websites.ivorydigital.uk/appointmentdemo/ is unchanged. This release improves the separate, database-backed service at bridebook.ivorydigital.uk; it does not replace that demonstration or change its Facebook link.

| Boutique workflow | Shared web service in this release |
|---|---|
| Calm, clear daily overview | Coloured statistics, selected day's visits, mini week, requests, next bride/preparation and activity |
| Proper appointment planner | Weekly time grid, day by stylist, agenda, overlapping visit lanes, click an empty slot, search and stylist/status/room/type filters |
| Visit management | Create, edit date/time/type/stylist/room/guests/notes, confirm, mark visited/no-show, cancel; saved on the server |
| Bride profiles | Name, contact, wedding date, budget, size, style, source, address, journey stage, comfort preferences and private team notes |
| Dress collection | Images, designers, prices, sizes, descriptions, hide/show, bride favourites and visit shortlists |
| Visit preparation | Four saved preparation checks, private visit notes, printable brief and downloadable calendar file |
| Cancellation list | Add existing/new brides, desired type, date range, guests/preferences, email an availability link, book into the diary and mark booked |
| Customer booking | Four steps: visit/date/stylist/guests, personal preferences, dress wish list, review and consent |
| Booking rules | Transactional staff/room conflicts, buffers, opening hours, closures, guest limits, per-type weekdays and public visibility |
| Exclusive visits | Whole boutique per visit type or selected weekdays, including conflict checks across all stylists and rooms |
| Boutique preferences | Reminder timing/off, optional auto-confirmation, Sunday guest allowance, type colours/descriptions and welcome tagline |
| Staff availability | Individual weekly shifts, days off, optional breaks, whole-day holidays and partial-day absences; day-diary shading and shared public/private booking checks |
| Team | Owner/staff accounts, invitations, enabled/disabled staff, editable names and job titles; owners control settings; booked staff and last-owner safeguards; atomic handover of upcoming visits |
| Emails | Real configured SMTP, shop-branded sender and Reply-To, requests/changes/reminders, compose to a bride, delivery queue/history/retry/cancel |
| Website integration | Copyable shop-specific iframe and direct booking link, usable on another provider's website |
| Exports | Complete profile/preferences/preparation/shortlist fields in own-shop appointment/bride/waitlist CSV and per-visit ICS; platform exports and bride data export remain available |
| Platform admin | Existing shops, people/access, all visits, manual invoices/PDFs/payment records, SMTP, notices, audit, backup and recovery controls retained |
| Privacy boundaries | Independent named shop sign-in, scoped records/files/exports, CSRF, private preparation notes, redacted activation links in shop message history |
| Safe upgrade | Additive schema changes, consistent pre-migration snapshot, full private pre-update backup, retained previous image, daily verified copies and isolated recovery verification |

## Explicit boundaries

- SMS consent/preferences can be recorded, but no text-message provider is connected. Email delivery uses the platform's SMTP settings.
- Calendar files are exports, not two-way calendar synchronisation.
- No card payment checkout, stock/POS system, automatic subscription billing, push notifications or connected native Android client is introduced by this release.
- “Sent” means accepted by the SMTP provider. Actual inbox delivery still needs checking with the configured provider after deployment.
- The service supports a single app container / SQLite writer on local TrueNAS storage. Docker build and restart must be checked on the actual NAS; local automated service/browser checks cannot certify that host.

## 1.3.0 workflow additions

- Three-step public booking, with optional preference and gown sections.
- Brides update their own preferences and move/cancel visits outside the owner-configured notice period (default 24 hours). The original visit remains booked if a change fails.
- Confirmed brides acknowledge attendance; moving a visit resets that acknowledgement.
- Gown records include sample size, colour, rail/location, made-to-order/sample-sale/off-the-peg status and temporary unavailability.
- Staff record gown order stages, ordered size/colour, arrival/fitting/collection dates, money received elsewhere and outstanding balance. This is a ledger, not payment checkout.
- Dated follow-up tasks, opt-in automatic service follow-up email (off by default), idempotent per bride/date. Private task notes are never emailed.
- Staff can approve a two-hour cancellation invitation after checking free-text preferences. Offers do not hold slots; acceptance rechecks availability in a transaction. Expired undelivered invitations are cancelled.
- A next-actions queue links directly to requests, unprepared visits, overdue follow-ups, gown arrivals, balances and failed emails.

SMS is still not connected; these workflows use the existing configured email service. No live customer messages are sent by the offline sales demo.

## 1.4.0 guided setup

- Eight resumable owner setup steps, automatic entry after sign-in until completed or deferred, and a workspace resume reminder.
- Per-boutique logo upload and generated brand palette, with preview, presets, colour code and owner-only changes. Public bride pages and named shop sign-in share the identity.
- Existing forms are reused with a return to the current setup step. Optional collection/logo uploads and solo-owner setup are supported. Explicit review counts are shown as review counts, not claimed configuration audits.
- Final setup validation checks open hours, an active public appointment type and an active team member. The guide explains test bookings and email delivery without sending messages or creating appointments itself.
- Existing multi-tenant access, CSRF, backups and public links are preserved. The host deployment and a full visual walkthrough still require verification; the cloud browser could not connect to the local preview in this session.

## 1.5.0 self-service trials

- Two-step signup with password selected up front; immediate private workspace/session and emailed login link. No email-wait barrier, card or automatic charge.
- Thirty days from signup, £20/month continuation by agreement, bespoke extras separately quoted.
- One transactional seven-day check-in, with Mark's reply address, actual remaining time after worker downtime and cancellation of stale unsent messages.
- Owner continuation enquiry and administrator trial list/extend/pause/activate controls. Payments are not collected by these controls.
- Expiry blocks writes and new online bookings while keeping records readable/exportable. Existing appointments and manually created boutiques are preserved. Additive schema v5 includes a private pre-migration snapshot.
- Trial links are built into the replacement demo at the same slug; website buttons remain staged until production signup has been verified.

## 1.6.0 launch checks and collection imports

- Separate platform recovery flow under `/admin/forgot`, with consistent administrator redirects after setup/reset/password changes.
- In-place setup/settings validation, field focus, preserved inputs/files, and unsaved-change protection after rejected saves.
- Eight advisory readiness checks and explicit, one-use inbox confirmation for a boutique test email. A link-scanner GET does not confirm delivery. Configuration changes invalidate the relevant check.
- Background website collection preparation, owner-reviewed designer/dress/photo imports, duplicate and superseded-job protection, public-address validation, and further batches from large collection pages.
- Semantic product cards/data attributes, designer-gallery descriptions and singular dress URLs are supported in addition to structured product metadata. Unreadable collections retain manual entry.
- Mobile/tablet-style widths and desktop layout checks use the actual rendered templates and scripts. These are browser emulations, not physical-device certification.
- Automated API/transport checks do not replace inbox delivery checks at each shop. Platform payment collection remains unconnected; invoice/payment recording is manual.
