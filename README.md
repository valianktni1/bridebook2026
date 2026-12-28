# Ivory Bridal · Bridebook 2026

Self-hosted bridal appointments service for Ivory Digital. Current app version **2.0.0**.

## Install Ivory Bridal

A signed-in owner or member of staff at an active boutique can install the app
even if app notifications are off. The welcome message comes first. **Continue
setup** reveals an install bar above setup. It is also available on Your day.
The three-day trial reminder takes priority over the bar. Dismiss the invitation
to pause it for 14 days for this member in this browser. **Boutique settings**
still offers installation. The app opens at the boutique’s usual sign-in address.

**Install app** opens the browser's installer when available. Otherwise the app
shows instructions for the device. Links opened inside social apps can be copied
to a browser. The copy contains only the boutique sign-in address. Reopening
offline displays a reconnect screen. No boutique records are cached.

In **Shops & websites**, open a boutique and choose **Hide install button** or
**Show install button**. This affects the offer for that boutique on the next page
load. It does not remove an installed shortcut, suspend access or change alerts.
Expired and paused trials have no installation offer.

## Optional app notifications

Notifications have a separate rollout and require device consent. A normal
update keeps the current rollout. For the first release, run the update command below with
`IVORY_PWA_PILOT=1 bash scripts/update-truenas.sh`. The update tests the new image
against a disposable database copy from the private backup, with networking disabled.
Only the active Marks Boutique workspace is enabled after the health and recovery checks.
The normal browser workflow remains available to every shop.

Open the [pilot workspace](https://bridebook.ivorydigital.uk/shop/marks-boutique).
Use **App & notifications**, install, reopen from the icon, sign in if prompted, enable
push and send a test. In Safari on iOS 16.4 or later, use Share → Add to Home Screen.
Test both phones with the app closed. Check that a tap opens the inbox. Check ordinary
desktop access too. Save preferences separately from enabling push on each device.
Quiet hours silence pushes while keeping inbox entries. The test button bypasses quiet
hours. An online booking is a lead. No external CRM or mailbox is monitored.
Payment alerts are for owners and follow recorded booking fees and order payments.
Outstanding alerts at 9 am cover unpaid booking fees and due dress balances.
Daily and next-day digests run at 8 am and 5 pm UK time. The inbox starts when the
team member opens notification settings. Sign-out and session expiry disconnect push.
Re-enable it after signing back in. The offline screen never stores private records.

After the pilot succeeds, run `docker exec bridebook2026-app python -m app.alerts all`
to include active shops and free trials. Use `docker exec bridebook2026-app python -m app.alerts off`
to stop all push and remove device links. No restart is needed. Keys are generated on
the server and encrypted with the existing backup key. Keep backups private. Allow
outbound HTTPS to browser push services. No app store accounts are involved.


Read [START-HERE.md](START-HERE.md) for the complete TrueNAS/Dockge installation.

Boutiques start with three steps. Full settings remain available from setup and the daily overview. A clear diary shows the next setup or launch check and the booking form. Appointments, requests, outstanding tasks, waiting list entries and order alerts keep the full daily view.


## Ivory Bridal 2.0

* Shops & websites opens on the searchable shop register. Trial progress shows the recorded start and end dates, setup reviews, appointment count and latest recorded shop team action. Only recorded actions appear here. A sign-in alone may leave no trace. Copy setup link gives the owner a normal sign-in route without a password or token.
* Owners can check hours, visit types and their booking link before completing optional branding and collection steps. The £20 monthly continuation request is available during setup. It still requires a separate agreement with the owner.
* Your day includes team gaps, rooms and owner performance figures. Conversion counts distinct brides with an attended appointment who also have a qualifying gown order. Stylist counts overlap when two stylists saw the same bride.
* Brides can browse bookable dates, filter times, join the waiting list, save a shortlist and download confirmed visits. Public waiting requests are unverified. Check contact details before making an offer. They do not create appointments or send invitations.
* Fitting history is a new private team record in centimetres. It is included in the shop's bride CSV, backed up with the database and removed by the existing bride anonymisation action. The upgrade creates the table without changing existing account or trial dates.
* The annual closure review uses a bundled [GOV.UK bank holiday calendar](https://www.gov.uk/bank-holidays.json) through 2029. Check for changes and refresh the data periodically. No dates close automatically. Contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).

### Local design review

With the Python development dependencies installed and the virtual environment active, use Node 22, run `npm install`, then `npm run storybook` or `npm run build-storybook`. Storybook uses temporary fictional boutiques rendered by FastAPI. The isolated views are for checking layout and local controls. Run `python -m pytest -q` and `python tests/run_browser.py` with Playwright and Chromium for the full save and navigation paths. Never point test scripts at a live database. Node and the generated views are excluded from the production image.

## Update your existing installation

From the TrueNAS root shell (the app source is already installed):

```sh
cd /mnt/apps/Bridalbookingapp &&
git pull --ff-only origin main &&
bash scripts/update-truenas.sh
```

This builds the image while the old app stays online, keeps the previous image, takes a consistent full private backup, recreates the app and checks that `/health` reports **2.0.0**. It preserves the client dataset, passwords and encrypted SMTP configuration. Existing Dockge YAML/image tag `bridebook2026:1.0.0` stays compatible. No new setup password or dataset is required.

The command uses the supplied `compose.yaml`. If you customised your Dockge settings, pass your actual host Compose file as the script's first argument instead: `bash scripts/update-truenas.sh /absolute/path/to/compose.yaml`. The updater checks the active Stripe settings before building. It stops if those settings would change or if there are local source changes. Keep private backups private.

See [FEATURE-COVERAGE.md](FEATURE-COVERAGE.md) for what is included and its boundaries. Existing public demo links are unchanged.

## Boutique workspace · 1.7.1

The diary opens on the day by stylist on larger screens and a daily agenda on phones. Week, Month, full search, filters and exports are still available. Only confirmed visits appear in the next visit card. Dated requests stay visible separately. Visit details open at the top with preparation and gowns available from the summary. Public booking uses selectable times with fee information, review and existing availability checks. No new database migration or change to payment settings. The separately published sales demo remains unchanged.

## Appointment review · 1.6.1

The live app now separates new details supplied by returning visitors from saved profiles, checks fees on cancellation invitations and offers an attendance correction for changes recorded from this release onwards. Use the diary search to find a bride across dates. The public booking form includes a review step, a dated receipt and a contact link for cancellation requests.

## Staff availability and operations

Version 1.3.0 adds individual shifts, weekly days off, lunch breaks, holidays and partial-day absences. Booking availability and the day planner respect them. A conflicting existing visit must be moved first. Platform admin and owner controls prevent disabling a booked stylist or removing the last active owner. Upcoming visits can be handed over atomically to another available stylist, with email notices.

CSV exports include complete bride preferences, preparation and shortlists. System & backups now controls verified daily backups and isolated recovery checks. Defaults: 03:00 UK time, 14 daily copies. The updater verifies a fresh restored copy on the NAS after checking app version 1.6.1.

Read [TEST-TOMORROW.md](TEST-TOMORROW.md) for Mark’s test checklist and [RECOVERY.md](RECOVERY.md) for scheduling, verification and disaster recovery.

## Direct installation

From your TrueNAS host root shell:

```sh
curl -fsSL https://raw.githubusercontent.com/valianktni1/bridebook2026/main/scripts/install-truenas.sh -o /tmp/bridebook2026-install.sh && bash /tmp/bridebook2026-install.sh
```

The installer builds the image and prints the Dockge YAML. Start it from the `bridebook2026` Dockge stack. First opening requires a private setup key and your own password for `admin@ivorydigital.uk`; there is no default password.

Includes shop/staff and bride accounts, isolated shop diaries, public booking forms, dress shortlists, waitlist, admin SMTP setup, manual PDF invoices, notices, delivery history, audit and backups.

The earlier Android APK remains an offline preview; a connected Android client is a later release. This is the shared web service.

Runtime database, uploads and credentials stay outside Git in `/mnt/photographers_data/Bridalbookingclientdata`. Do not commit them. Test-only account passwords in `tests/` are for disposable local instances, never deployment accounts.

See [VALIDATION.md](VALIDATION.md) for checks and deployment limitations.

## Shop portals

- Staff sign-in and diary: `/shop/SHOP-CODE`
- Customer booking form: `/book/SHOP-CODE`
- Platform administration: `/admin`
- Admin management of a boutique: `/admin/shops/SHOP-CODE`

Shop sign-in never reuses the platform administrator session. Each shop keeps an independent session; admin and shop logins can coexist in one browser. The original Dockge image tag is retained for deployment compatibility. See START-HERE.md for the update command.

## Refresh the public appointments demonstration

After pulling this release, run `bash scripts/publish-sales-demo.sh` from the source directory on TrueNAS. This updates the original `/appointmentdemo/` link inside your existing `leadwebsites` container, retains the old HTML privately in that service’s config dataset and preserves its admin entry and view counts. It does not delete any demo or change either Serena demo.

The 1.6.1 demo uses the live templates, styles, appointment wizard and staff controls with a fictional boutique. The top bar switches between staff, public booking and the bride’s account. The tour simulates actions in memory and resets when refreshed. No backend is attached. A small number of settings and administrative actions only show how the screens work. The free trial link opens the real signup page. Video playback uses YouTube only when selected.

The deployable file is `sales-demo/index.html`. To regenerate it in a separate build checkout with the app's Python dependencies and Node installed, run `python sales-demo/render.py && node sales-demo/build.mjs`. The renderer creates an isolated temporary database and produces a local intermediate file, `sales-demo/pages.b64`. The archived React source in `sales-demo/source` provides the sample gown assets. Avoid using the former React build for this release.


## Guided boutique setup and visual identity

Owners can start after trial signup or after accepting an invitation. Each screen saves separately.

1. **Your boutique** suggests contact details, branding and opening times from a public boutique website. The lookup checks the site and up to two linked contact pages. Suggestions are editable. Sign-in details stay unchanged. A website and logo are optional.
2. **Hours & visits** lets the owner review suggested days, restore previous hours, select online appointments and confirm durations, guest limits, fitting rooms and gaps. Split or conflicting times need review. A shop needs one available appointment that fits its team’s normal hours.
3. **Booking page** previews the boutique and its visits. The owner can request an email test, open the real form to check times, copy the link or embed code, and finish. The preview cannot submit appointments. The separate live form can.

**Finish later** keeps previously saved steps. Owners can resume from their workspace and use **More settings to explore later** for staff, dresses, reminders and detailed rules. Older settings links still work. Existing completed setups stay complete. Setup is separate from the launch checks. Existing booking forms remain available under their existing rules.

Owners and platform administrators can upload a PNG/JPEG/WebP logo (2 MB / 12 megapixels maximum) and choose a six-digit brand colour. The server decodes and re-encodes logos as PNG and stores them with the existing private uploads. The workspace, named shop sign-in, booking form and bride area use the boutique's identity. Platform administration and other boutiques keep their own appearance. Buttons use a shade with at least 4.5:1 contrast against white; soft card colours and decorative diary shades are derived from the selected colour. Status badges retain text and semantic colours. Changes can be previewed before saving; presets and an exact hex input are provided.

Setup uses the existing validated settings, visit, staff and dress actions. It never creates a test booking or sends a test email automatically. Stylist invitations send real account invitations when explicitly submitted. Email readiness is a configuration indicator, not proof of delivery. Logo and collection steps may be reviewed without uploads; a solo owner needs no extra stylist. Finishing validates open hours, a public visit type and an active team member again.

No schema migration is needed: branding and progress use the existing settings table. Logos are included in full backups and checked during recovery verification. Replaced logo files are retained privately with uploads so older backups remain recoverable. The public static sales demo remains separate; this release updates the working service.

## Free boutique trials · 1.5.0

Public signup is `/signup`: two short client-side steps collect name/email/boutique, then a chosen password and confirmation. Without JavaScript, both steps are visible. Server-side validation, CSRF, password hashing, honeypot and persistent per-email/IP/global limits apply. The account, private boutique, default visit types, 30-day entitlement, welcome email and scoped session are created in one transaction. Owners immediately enter guided setup without waiting for email. The welcome message contains their personal login URL/shop code and never their password. This intentionally does not require an email-verification round trip before access. Existing owner/staff emails cannot start another trial; Mark can help with access or another boutique.

The trial begins at successful registration and lasts exactly 30×24 hours. No card is collected and no payment/subscription is started. Continued access is **£20/month** by agreement with Mark; additional bespoke development is quoted separately. The public demo remains separate and uses fictional data. Signup can work while SMTP is unavailable, but welcome/check-in messages then remain queued: configure and test SMTP before promoting signup.

The existing mail worker checks trials every 15 seconds and queues one friendly owner check-in at seven days remaining. It links to the owner's trial page, offers £20/month, explains bespoke additions and that no charge occurs automatically, and replies go to sales@ivorydigital.uk. The queue marker and message are committed together. After worker downtime it uses the actual remaining days; unsent check-ins are cancelled after expiry, pause, conversion or more than a day queued. Sent means SMTP acceptance, not guaranteed inbox delivery.

Owners can request continuation once from My trial & continuation, with an optional note to Mark. No payment or activation occurs on that click. In platform admin → Trials & continuation, Mark can review requests, extend 7/14/30 days, pause access or activate £20/month continuation after agreement. Billing/collection is arranged separately. Existing manually created boutiques receive no trial expiry. A trial extension does not resend a previously queued check-in.

Expiry is checked on every write and inside booking creation, not just by a scheduled task. Expired/paused owners can still sign in, view/export records, change their password and request continuation. Editing and new online booking are paused; existing appointments are not cancelled or deleted. Public visitors see boutique contact information, not a billing message. Records are retained for review/export; the service does not automatically delete trial data. The normal administrative privacy/deletion process remains available through Mark.

Publish the demo separately after confirming version 1.6.1 is running. WordPress trial calls to action are prepared as draft page 388 and `sales-demo/website-trial-page.json` for original page 253; publish them only after confirming the public signup URL works through the live reverse proxy.

## Import a boutique's existing collection

During **Your boutique**, owners can save their website address. In **Your collection**, or later in **Dress collection**, **Import from my website** opens an optional, owner-reviewed import. The signup page also describes this time-saving feature.

The reader looks at up to ten public pages per scan and previews up to 24 possible dresses. It reads Product JSON-LD and product page metadata, with a cautious heading/photo fallback on dress detail pages; designer links and product brands can become saved designer suggestions. Owners choose the designer names and dresses to add, edit names/descriptions/GBP prices, and choose photos individually. Website details never create dresses until the owner confirms the preview. Uploaded photos are copied and re-encoded into the app's normal uploads, so full backups include them. Unavailable photos are reported without losing the imported dress. A missing price is shown as “Price on request”, not a free dress.

Use a collection or individual dress URL for additional batches. Supported website layouts vary; blocked sites, browser-only collections, incomplete product data and missing pictures may need manual entry. The feature is a one-time import, not an inventory sync. It does not import login-protected content, sizes, live availability, stock levels or designer licensing rights. The boutique confirms it can reuse the selected details and images.

Duplicate source records and dress/designer name pairs are skipped. A preview expires after one hour. Replacing or applying a preview invalidates the old token; concurrent submissions are rechecked under a database transaction. Boutique data and previews stay scoped to the owner or platform administrator. Website reading is bounded and rate-limited, respects robots rules, and restricts connections/redirects to public HTTP(S) addresses with pinned, validated DNS results. Photos can be on public image CDNs; pages stay on the boutique's domain. No additional dependency or schema migration is required. Website address, designer suggestions, source mappings and temporary preview metadata use existing settings records.

Suggested sales copy: **“Already have your dresses on your website? Save setup time by importing designers, dress details and photos from compatible websites, then review what you want to add.”** Do not promise complete imports from every website or an unmeasured financial saving.

### Website search while the owner finishes setup

Saving a website address in **Your boutique** now queues the collection search after the settings response has been sent. The owner can continue through visit types, staff and the rest of setup while the reader prepares a preview. Collection setup shows whether the search is running or ready, and links to the results. The import preview can refresh itself when it becomes ready, provided the owner has not started editing its form. Other setup pages never refresh automatically, and typed changes are preserved.

Saving the same website again does not repeat a running/completed search. Changing or clearing the website invalidates the previous job so old results cannot replace the new website's preview. Searches are bounded to three active readers per app process and retain the existing per-boutique scan limit. Busy or interrupted searches show a retry option instead of blocking setup. A container restart does not resume a pending scan; a stale job becomes retryable after 90 seconds. Designers, dresses and photos still require review and confirmation before they are added to the collection.

## Launch polish · 1.6.0

Platform setup, password recovery and password changes return administrators to `/admin`; `/admin/forgot` is separate from boutique recovery. Setup and boutique settings show validation errors on the form, keep entered values and selected files, focus the relevant field where known, and prevent moving on after a failed save with unsaved choices. Local logo previews are permitted by the image policy; script restrictions remain unchanged.

Owners and administrators have **Ready for bookings** in the shop navigation and the final setup steps. Its eight checks cover an activated owner, contact details, hours/rooms, public visit types, recurring staff coverage, a recipient-confirmed test email, owner review of the public form, and an active account/trial. A test email is queued only when explicitly requested. It goes to the boutique contact address and includes a one-use, 24-hour confirmation link. Opening the link alone does not complete the check; the recipient must press Confirm receipt. Provider acceptance alone is not inbox confirmation. Contact or SMTP changes invalidate the email check; booking configuration changes invalidate the form review. Existing public booking links are not disabled by this advisory checklist.

Collection imports now also read semantic dress cards and explicit product data attributes, recognise designer lists in page descriptions, and support singular `/dress/` URLs. Price ranges are left blank for owner review rather than treated as fixed prices. Repeated scans of a large collection page offer the next unimported batch (up to 24 choices at a time; up to 300 readable cards considered from the bounded scan).

This release does not connect automatic subscription collection or a card checkout. Existing invoices and payment records remain manual. Payment provider integration and live billing verification are separate work before automatically charging boutiques.
