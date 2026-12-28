# Validation — Bridebook 2026 studio 1.2.0

Checked 10 December 2026 in an isolated Python 3.12 environment with the pinned production dependencies. No live TrueNAS database, account or SMTP provider was used for these tests.

## Automated service and upgrade checks — 56 passed

Run `python -m pytest -q` after installing requirements-dev.txt. Checks cover:

- Forced one-use administrator setup, closed setup after restart, password hashing and encrypted SMTP credentials.
- All admin and boutique sections render; independent shop/admin sessions, password activation and account selection.
- CSRF/origin/request-size boundaries; shop and bride record access, scoped invoices and exports.
- Transactional booking races, individual bride overlaps, availability, cancellation email handling and suspended shops.
- A real legacy schema upgrades additively; records/password hashes remain, consistent snapshots are created once, and integrity checks pass.
- Whole-boutique exclusion across rooms/stylists, weekday restrictions, Sunday guest limits, auto-confirmation and hidden public visit types.
- Rich profiles, manual waitlist-to-appointment conversion, saved visit preparation, private print briefs and ICS exports.
- Cross-shop identifiers rejected by new view/edit/preparation/profile/export-related routes; unverified public requests cannot overwrite profiles or global favourites.
- Failed edits roll back; CSV formula prefixes are escaped; shop email previews redact password links and exclude account/billing messages.
- Admin and boutique SMTP messages contain complete recipient/subject/body fields; boutique Reply-To and sender naming are verified with a fake transport.
- Reminder timing and idempotence; original invoice/PDF/export/full-backup functionality.
- Upgrade shell command ordering with simulated Docker failures: build/config/backup/local-source failures prevent recreation. The actual inline backup code is run against disposable SQLite/key/upload fixtures and its ZIP is verified.

## Real browser checks

`python tests/run_browser.py` starts a disposable local instance with email delivery off. Playwright Chromium exercises:

- First-time setup, administrator sign-in, shop creation and managing its workspace.
- Two simultaneous different-stylist/room visits, week/day/agenda layouts, rich profile editing, waitlist addition and settings.
- Opening a visit, saving/reloading preparation checks/private notes, printing brief response, calendar export and editing a visit time.
- The full four-step mobile customer journey, including dress selection and a real saved booking/thank-you page.
- Rejected form submissions retain typed details in the open dialog.
- Desktop and 412px mobile screenshots; no document overflow on overview, diary, brides, settings, website code or messages. The diary itself scrolls horizontally on narrow screens.
- Owner invitation, independent named-shop sign-in/logout while an administrator stays signed in; no uncaught browser script errors.

Screenshots are disposable QA artifacts and contain only invented test customers. The public demonstration was not changed.

## Deployment checks still performed on the NAS

Docker is unavailable in this build environment. The update script therefore builds on TrueNAS, verifies a full backup before restart and requires the actual app health endpoint to return version 1.2.0. The Docker orchestration tests above use a simulated CLI; they do not prove a real Docker image build or host/proxy setup. After updating, check the domain, Marks Boutique sign-in, one booking, and an email delivered to your own inbox. Real SMTP delivery had already been confirmed by Mark on the previous deployment; this release's transport changes were tested with a mock.

The Android preview APK remains offline and unchanged. SMS, payments, two-way calendar sync and app-store submission have not been tested or implemented by this release.

## Operations completion checks added in 1.2.0

- Shift boundaries, lunch breaks, holidays and partial absences affect both staff-selected and public availability. Conflicting existing visits prevent schedule changes.
- Admin controls preserve the last active owner and require a booked stylist’s visits to be reassigned before disabling them.
- Multi-visit reassignment is all-or-nothing; a later conflict rolls back earlier moves and queued notifications. Successful handover sends a notice while preserving visit times/rooms/durations.
- Cross-shop/staff permissions apply to the new availability controls. CSV fields include profiles and prep, keep zero values, escape spreadsheet formulas and have stable empty-export headers.
- Daily backups catch up once per UK date, prune only old scheduled archives after verification, preserve manual copies, and retain failure status without removing the last good archive.
- Recovery verification detects bad encryption keys, missing referenced images, malformed archives and traversal paths. It leaves live booking records unchanged.
- A complete isolated restore starts through the real FastAPI lifespan; admin and named-shop sign-in, bride preferences and stored SMTP credential decryption are verified.
- Browser checks now save individual hours and a break, show unavailable day-diary shading, add a holiday, run the admin recovery check and download a full-profile CSV.
- Update-script simulation includes a failed post-start recovery check: the app remains healthy and no automatic data rollback is attempted.

Actual Docker builds, the user’s real SMTP provider, TrueNAS snapshots and an actual NAS disaster restore remain outside this workspace. The updater now performs isolated recovery verification on the NAS itself when Mark applies the release. No live NAS dataset has been replaced during development.

## Website collection import · 11 December 2026

108 pytest checks pass, including 29 collection import checks covering parsed product/designer data, GBP prices and metadata fallback, robots rules, public IP/DNS pinning and redirect validation, private/transition-address rejection, scoped previews and photo downloads, chosen-entry imports, designer-only imports, duplicate/replay protection, permission and CSRF checks, staff/other-boutique rejection, expired previews, unavailable images, transaction/file rollback, and saved onboarding website addresses. Imported photos are decoded and re-encoded in disposable tests. Missing dress prices render as “Price on request”. No live account or mail provider was used.

`tests/run_import_browser.py` provides a disposable mobile/desktop browser journey with a simulated public website and photo, covering signup, import preview, editing, explicit selection and copying a photo into the collection. This browser run was **not completed in this environment**: the installed Chromium launcher lacks its browser binary, and downloading Playwright's browser was blocked. A public-site smoke check was also unavailable because external DNS resolution failed here. Real boutique-site compatibility, live NAS network access and visual browser verification therefore still need checking after deployment. No live imports or NAS changes were performed from this environment.

## Background collection preparation

116 pytest checks pass after adding background website searches. Eight additional checks cover returning the settings response before scanning, access to later setup steps while a job is pending, avoiding repeated scans for unchanged websites, discarding superseded/cleared-site results, retrying interrupted jobs, friendly failure/busy states, scoped status reads and staff restrictions. A Node check exercises the polling script's navigation rules: it refreshes a newly ready import preview only when that preview has no unsaved changes; other setup pages, existing editable previews and expired sign-ins never trigger an automatic refresh. This is a script/DOM simulation, not a visual browser test. The browser/live-site limitations above still apply.

## Launch polish · 1.6.0 · 11 December 2026

124 pytest checks pass. Added coverage includes separate admin recovery and password redirects, specific transactional form errors, local-logo image policy without relaxing script policy, all readiness checks, explicit recipient confirmation, provider-accepted-but-unconfirmed states, link-scanner GET safety, one-use/expired/replaced email links, SMTP/contact invalidation, CSRF, boutique/staff isolation, private test-email links, semantic product cards/designer-gallery descriptions, fixed-price versus range handling, and subsequent import batches.

A live Firecrawl browser exercised an explicitly authorised, labelled test boutique on the existing NAS deployment. Signup opened onboarding at 390px without document overflow. Its welcome and password-reset emails were independently found in the user's controlled inbox, and following the reset link allowed a new password and successful shop sign-in. The test shop remains clearly labelled for further checks. No real client was contacted or booked. Staff/customer live email tests still require a second controlled address; they are not claimed as completed.

Current 1.6.0 server templates/scripts were also exercised in an isolated real Chromium session through intercepted test responses, with the application's actual security policy and fonts. Fifteen layout checks (brand, details, team, readiness and import at 390px, 412px and 1440px) had no horizontal document overflow; local logo previews worked at all three widths and no page-script errors occurred. A rejected settings save retained the name and room value, displayed/focused the field error, and blocked advancing with unsaved changes. These checks use generated server snapshots and a controlled error response; they are not an end-to-end live run of the not-yet-deployed 1.6.0 service or physical phone tests. Reproduce the snapshot harness with `python tests/render_launch_snapshots.py` and `node tests/browser_launch.cjs` where Playwright Chromium is available. The local execution environment blocks Chromium's process IPC, so the isolated browser checks ran through the browser connector instead.

Three real public collection pages were retrieved and passed to the actual parser: Wife To Be's bridal collection yielded four designer names and no named dress entries; Bridal by Brittany Ann's collection yielded 119 readable dress cards with photos; Serenity Brides' bridal collection yielded 196 readable dress cards with photos and designer attributes. Those are parser observations, not inventory guarantees. Full copied website HTML stays out of Git. Outbound reading from the actual NAS and each boutique's website permissions/layout still affect results.

The updater now requires `/health` version 1.6.0 and keeps its pre-update private backup and isolated recovery verification. No live NAS deployment, production migration, automatic payment collection or subscription charge was performed by this work.

## Boutique installation

Run `python tests/run_install_browser.py` with Python Playwright and Chromium
installed. Set `CHROMIUM_PATH` to select a local binary. The script uses an isolated
database and disables the email, backup and push workers. It checks signup,
manifest validation, service worker scope, the offline response, per-device
guidance, reminder dismissal and the admin switch. OS prompt responses and
standalone display are simulated. Confirm the final system install and launch
on a real phone before claiming hardware coverage.
