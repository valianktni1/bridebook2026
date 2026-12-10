# Ivory Bridal studio release — 1.2.0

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
