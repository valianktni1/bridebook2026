# Ivory Bridal · Bridebook 2026

Self-hosted bridal appointments service for Ivory Digital.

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
