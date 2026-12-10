# Ivory Bridal · Bridebook 2026

Self-hosted bridal appointments service for Ivory Digital. Current app version: **1.0.1**.

Read [START-HERE.md](START-HERE.md) for the complete TrueNAS/Dockge installation.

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
