# Ivory Bridal · Bridebook 2026

Self-hosted bridal appointments service for Ivory Digital. Current app version: **1.4.0**.

Read [START-HERE.md](START-HERE.md) for the complete TrueNAS/Dockge installation.

## Update your existing installation

From the TrueNAS root shell (the app source is already installed):

```sh
cd /mnt/apps/Bridalbookingapp &&
git pull --ff-only origin main &&
bash scripts/update-truenas.sh
```

This builds the image while the old app stays online, keeps the previous image, takes a consistent full private backup, recreates the app and checks that `/health` reports **1.4.0**. It preserves the client dataset, passwords and encrypted SMTP configuration. Existing Dockge YAML/image tag `bridebook2026:1.0.0` stays compatible. No new setup password or dataset is required.

The command uses the supplied `compose.yaml`. If you customised your Dockge settings, pass your actual host Compose file as the script's first argument instead: `bash scripts/update-truenas.sh /absolute/path/to/compose.yaml`. Local source changes stop the update for review. Keep private backups private.

See [FEATURE-COVERAGE.md](FEATURE-COVERAGE.md) for what is included and its boundaries. Existing public demo links are unchanged.

## Staff availability and operations

Version 1.3.0 adds individual shifts, weekly days off, lunch breaks, holidays and partial-day absences. Booking availability and the day planner respect them. A conflicting existing visit must be moved first. Platform admin and owner controls prevent disabling a booked stylist or removing the last active owner. Upcoming visits can be handed over atomically to another available stylist, with email notices.

CSV exports include complete bride preferences, preparation and shortlists. System & backups now controls verified daily backups and isolated recovery checks. Defaults: 03:00 UK time, 14 daily copies. The updater verifies a fresh restored copy on the NAS after checking app version 1.4.0.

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

The refreshed sample has clearer boutique-owner context, direct contact links, a three-step booking, bride-area preview, gown order tracking, richer sample records and a daily action queue. Message automation is simulated and labelled. The working app uses its configured email service.

A few page views cannot establish a conversion problem. The previous page mixed a sample staff dashboard with a storage warning and no direct enquiry route. This release addresses those observable obstacles; it does not invent a price or claim a conversion increase.

## Guided boutique setup and visual identity · 1.4.0

After Mark creates a boutique and sends its owner invitation, the owner's first sign-in opens an eight-step setup guide: logo/colour, boutique details and opening hours, visit types, team availability, optional gown collection, booking/email rules, website form and an everyday-tools tour. Review progress is saved per boutique. Owners can finish later, resume from the workspace reminder or revisit Setup & branding at any time. This does not add public signup, trial billing or a new publishing gate. Existing booking forms remain available under their existing rules.

Owners and platform administrators can upload a PNG/JPEG/WebP logo (2 MB / 12 megapixels maximum) and choose a six-digit brand colour. The server decodes and re-encodes logos as PNG and stores them with the existing private uploads. The workspace, named shop sign-in, booking form and bride area use the boutique's identity. Platform administration and other boutiques keep their own appearance. Buttons use a shade with at least 4.5:1 contrast against white; soft card colours and decorative diary shades are derived from the selected colour. Status badges retain text and semantic colours. Changes can be previewed before saving; presets and an exact hex input are provided.

Setup uses the existing validated settings, visit, staff and dress actions. It never creates a test booking or sends a test email automatically. Stylist invitations send real account invitations when explicitly submitted. Email readiness is a configuration indicator, not proof of delivery. Logo and collection steps may be reviewed without uploads; a solo owner needs no extra stylist. Finishing validates open hours, a public visit type and an active team member again.

No schema migration is needed: branding and progress use the existing settings table. Logos are included in full backups and checked during recovery verification. Replaced logo files are retained privately with uploads so older backups remain recoverable. The public static sales demo remains separate; this release updates the working service.
