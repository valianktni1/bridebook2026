# Validation — Bridebook 2026 v1.0.0

Checked on 10 December 2026, using a fresh Python 3.12 virtual environment installed from this package’s dependencies. Production dependencies are pinned in requirements.lock.txt.

## Service checks — 14 passing

- First-time administrator setup requires the local one-use key; an incorrect key cannot create an administrator.
- Setup closes after success and does not reopen after restart; password hashes are stored, not plaintext passwords.
- Every platform admin tab and every shop workspace tab renders successfully.
- POST forms enforce CSRF protection; forged forms, a foreign origin and malformed tokens are rejected.
- Legitimate browser navigation with Origin: null still requires a valid CSRF token.
- Chunked or ordinary request bodies are bounded to 6 MB; dress images are limited separately to 5 MB and 20 megapixels.
- A shop owner cannot open platform administration or select another shop’s workspace.
- A bride can only access her own bookings, cannot cancel another bride’s visit, and never receives private staff notes.
- Two simultaneous contenders for one stylist/room slot produce exactly one booking.
- A public booking cannot overwrite an existing bride’s personal details.
- SMTP passwords are encrypted and are not echoed into admin HTML.
- Manual invoices calculate exact pence; PDF output is generated; issuing twice is rejected; issued invoices can be marked paid.
- A mocked mail transport processes the invoice queue without contacting any real recipient or SMTP provider.
- Cancelling an appointment cancels its unsent booking emails, retaining only the new cancellation message.
- A downloaded full backup opens as a valid SQLite snapshot and includes the encryption key; account CSV exports omit password hashes.
- An owner cannot read another shop’s PDF invoice; suspending a shop blocks private sign-in and its public form.

Several test functions cover multiple related checks, hence 14 passing tests for the scenarios above.

## Browser checks — passing

A disposable local service was launched with an empty data directory, with outgoing mail disabled. Playwright/Chromium completed:

1. Mandatory first-opening setup, local setup key and creation of the administrator password.
2. Administrator sign-in and desktop overview at 1440 pixels wide.
3. Creation of a shop and invitation queued to a reserved example.com address.
4. Opening that shop’s diary from platform administration.
5. Email settings with no saved password exposed.
6. Mobile email administration at 412 pixels wide, with no horizontal page overflow.
7. Public booking form, including when the viewer is signed in as administrator, displaying the public layout without admin controls.
8. No browser JavaScript page errors.

Desktop and mobile screenshots were inspected during development. They are QA output, not customer data. Browser fixtures are created only in a disposable temporary directory; no sample accounts or passwords ship in the deployment database.

## Deployment configuration checks

The Compose YAML was parsed and checked for stack name bridebook2026, absolute app build context, exact client data bind mount, domain and 30068:8000 port mapping. The application uses one container, a local SQLite database, one application worker and one email worker thread. The container configuration uses non-root UID/GID 568, a read-only application filesystem, no extra Linux capabilities and a health check.

Docker/TrueNAS are not available in this build environment, so a Docker image build, actual TrueNAS permissions, proxy/DNS/certificate operation and server backup restoration have not been executed here. SMTP configuration and real delivery require the owner’s provider settings and a test to their own inbox. This is not an external penetration test or an App Store/Google Play approval.

The earlier Android APK is still an offline preview. This package delivers the shared web service; a connected Android client remains the next release after the service is deployed.

## v1.0.1 — named, independent shop portals

21 service tests pass. Added coverage verifies that `/shop/slug` shows a branded shop sign-in while an administrator is already authenticated; a shop login/logout does not replace or clear the admin session; platform credentials cannot log into a shop; cookies cannot be reused for another shop; owner password setup returns to that shop; shop password recovery cannot target the administrator; old admin shortcuts redirect to named admin management paths; and an admin and shop owner sharing the same email/password still enter the correct portal. Existing booking, invoicing, backup, CSRF and isolation checks continue passing.

The browser suite completes first setup, admin sign-in and shop creation, then follows the owner invitation in that same browser. It checks the named shop login on mobile, signs in as the owner, opens and saves shop settings, signs out of the shop and confirms the admin session remains available. No JavaScript page errors or mobile horizontal overflow were observed. The public customer form still renders separately.

The database schema is unchanged. Deployment on the user's NAS still requires pulling, rebuilding and recreating the app. No live server was modified from this build environment.
