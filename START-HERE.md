# Bridebook 2026 — studio release 1.2.0

This package is the working shared web service for Mark’s Ivory Digital bridal appointments product. It starts empty, without demo customers or a default password. The Android APK supplied earlier is still the offline preview; it does not yet connect to this service. Deploy and check this service first, then build the connected Android client against the real domain.

## Your exact installation

| Setting | Value |
|---|---|
| Dockge stack name | `bridebook2026` |
| App source and Docker build context | `/mnt/apps/Bridalbookingapp` |
| Persistent client data | `/mnt/photographers_data/Bridalbookingclientdata` |
| Public domain | `https://bridebook.ivorydigital.uk` |
| TrueNAS host port | `30068` |
| Container port | `8000` |
| Administrator email | `admin@ivorydigital.uk` |
| App user | UID/GID `568:568` |

### 1. Install directly from the TrueNAS root shell

Source repository: https://github.com/valianktni1/bridebook2026

No ZIP copying is needed. Paste this into the TrueNAS host root shell:

```sh
curl -fsSL https://raw.githubusercontent.com/valianktni1/bridebook2026/main/scripts/install-truenas.sh -o /tmp/bridebook2026-install.sh && bash /tmp/bridebook2026-install.sh
```

The installer downloads this app into `/mnt/apps/Bridalbookingapp`, prepares the private data directory for UID/GID 568, and builds the local Docker image `bridebook2026:1.0.0`. It checks that Docker is running and refuses to overwrite an unrelated repository, a nonempty non-Git directory or uncommitted local changes. It never deletes client data or starts/replaces a container.

The repository is currently public at the owner's request. It contains source and disposable test fixtures only; runtime data, keys and credentials are excluded. If you later make it private, anonymous downloads/clones will stop working and need your own server GitHub authentication. Never put passwords or data files in Git.

Both datasets should be local TrueNAS storage, not an SMB/NFS mount. The database, encryption key, dress images and temporary on-demand backup files all live beneath `/mnt/photographers_data/Bridalbookingclientdata`, separate from source updates. This release uses one app container with local SQLite WAL, one application worker and a background email worker; no separate database container or exposed database port is required.

### 2. Directory permissions

The installer runs `scripts/prepare-data.sh`. It changes only the supplied data directory's root ownership to 568:568 and mode to 700; it does not recursively change other datasets or existing files. If a TrueNAS ACL prevents this, grant UID 568 access to this dataset in TrueNAS permissions. Do not use chmod 777. Restored files must also have suitable access for UID 568.

### 3. Start it in Dockge

Create/open the stack **bridebook2026**. Paste the complete `compose.yaml` printed at the end of the installer into the Compose editor, and click **Deploy**. The image was built on the host first; Dockge runs that local image, without needing a source-folder mount or an Internet image registry. The YAML deliberately uses `pull_policy: never` and has no `build` block.

Run only one app container against this database. For future updates, take a backup, rerun the installer with a clean checkout, then recreate the app in Dockge so it uses the newly built image. Existing client data is preserved.

### Named shop sign-in (v1.0.1)

Every shop now has a branded staff sign-in and workspace at `/shop/SHOP-CODE`, for example `/shop/willow-bridal`. Use the **Shop staff sign-in** button in platform administration to open it. It does not reuse an administrator login. Platform admin and each shop use separate sessions, so you can test them in the same browser without logging out of admin.

Owners and staff stay at the named shop path for diary tabs, settings, password changes and logout. Owner invitation/password links return to that shop's sign-in after the password is saved. The public customer form remains `/book/SHOP-CODE`. An administrator manages a shop through `/admin/shops/SHOP-CODE`; the old ID-based shortcut redirects there.

To apply the studio update to an existing installation from your TrueNAS root shell:

```sh
cd /mnt/apps/Bridalbookingapp &&
git pull --ff-only origin main &&
bash scripts/update-truenas.sh
```

The script first checks the existing container and data mount, retains the old image, builds the new one, creates and verifies a complete private backup, recreates the app and checks version **1.2.0**. The first upgraded start adds new fields/tables and makes an additional consistent pre-migration database snapshot. Existing shop/customer records, password hashes, sessions, uploads and SMTP configuration remain in the same data dataset. No default password or demo records are inserted. The image tag stays `1.0.0` to match the supplied Dockge YAML.

If you have customised your Dockge Compose settings, pass the host path of that Compose file as the script's first argument. The script otherwise uses the supplied repository file. It stops on local source changes, a failed build or a failed backup. A failed health check prints a log command; it does not blindly restore a database over newer customer writes.

### 4. Set up the Nginx proxy

Create a proxy host for `bridebook.ivorydigital.uk`:

| Nginx setting | Value |
|---|---|
| Forward scheme | `http` |
| Forward host | Your TrueNAS LAN IP |
| Forward port | `30068` |
| SSL | Valid certificate for the domain |
| Force SSL | Enabled |

Use the domain over HTTPS for sign-in. Production session cookies are deliberately Secure and will not work over a plain HTTP LAN address. `/health` can be checked over the LAN without signing in. Websockets are not required. Do not enable proxy caching. Allow an upload size of 6 MB, for example `client_max_body_size 6m;` in this proxy host’s advanced configuration. Keep port 30068 restricted to your trusted LAN/proxy, rather than exposing it directly to the Internet. The app accepts the configured domain and localhost health checks; it does not trust forwarded client IP headers, so rate limits share the proxy’s address as well as separate email-account limits.

### 5. Create your password on first opening

Open `https://bridebook.ivorydigital.uk`. You will be taken to **First-time setup**, where you must create your own administrator password of at least 12 characters and repeat it. The login email is fixed to `admin@ivorydigital.uk`.

Read your one-use setup key in your own TrueNAS shell:

```sh
cat /mnt/photographers_data/Bridalbookingclientdata/bootstrap-token.txt
```

Paste it into the setup key field. There is no default administrator password. The key prevents someone else claiming the public installation first. It is removed after successful setup, and setup cannot create another administrator. Do not post that key or your password in chat. If setup is unfinished and you lose the key, read the same file again.

### 6. Configure your email

In **Email & notices → Sending settings**, enter your provider’s SMTP host, port, username and password. Use STARTTLS (commonly port 587) or SSL/TLS (commonly port 465), according to your provider. The sender defaults to `admin@ivorydigital.uk`. Blank password fields preserve the saved credential. Enable sending, save, then queue a test to your own inbox.

The SMTP password is encrypted in the database; the key stays in the private data directory and is included in full backups. It is never displayed back in forms. Protect the whole dataset and backups: the database contains customer information, and the backup plus its key can recover the SMTP credential. SMTP TLS certificates are verified; plaintext connections are not supported.

The worker checks every 15 seconds and sends one queued message per cycle. Authentication/delivery failures are shown in the history and retried up to four attempts, then marked failed. If sending is disabled, messages remain queued. “Sent” means the provider accepted the message, not proof of inbox delivery or reading. An interrupted send is marked uncertain/failed; check the mailbox before manually retrying to avoid duplicates. Use provider-required sender verification, SPF/DKIM configuration and an app password if applicable.

### 7. Create your first shop

Go to **Shops & websites → Add a shop**. Enter the shop’s name, a unique code (such as `willow-bridal`), contact email, owner name and sign-in email. The service creates visit types and queues the owner’s password invitation. The owner selects their own password from the single-use email link. Links expire after seven days; use **People & access → Send password link** to issue another one.

Open **Manage shop** from your admin panel, or have the owner use the shop-specific **Shop staff sign-in** link. Set its UK opening hours, visit durations, guest limits, fitting rooms, buffer, closed dates and staff. Invite extra stylists; they set their own passwords. Owners manage staff and settings. Staff manage the diary, brides and dresses without platform-wide access.

In **Your website form**, copy the shop-specific iframe into an HTML block in WordPress, Elementor or another builder. You can also share the direct `/book/shop-code` link. This is a real server-backed form: requests appear in that shop’s diary. Third-party cookies are not required for making a public request.

Requests reserve a stylist/room slot and await manual shop confirmation by default. Owners can enable immediate confirmation in Boutique settings. The service checks opening hours, closures, staff, rooms, visit length and buffers inside a database write transaction. A bride cannot overlap their own existing visit. The diary allows confirming, marking visited/no-show, cancelling and moving appointments. Email notices are queued for requests, confirmation, cancellation and rescheduling. Confirmed visits get one reminder within the shop’s selected 12/24/48/72-hour window; owners can switch reminders off. Times use Europe/London.

Brides receive a private account link by email. Their area shows only their own visits, lets them cancel, save dress favourites and join the cancellation list. They contact the boutique to reschedule. There are no shared demo logins. A bride can request at several shops; if the same email/password matches several shops, the sign-in form asks for the shop code. Bride account details are not overwritten by unverified public forms.

## Your platform admin controls

- Overview with active shops, brides, requests and outstanding invoices.
- Create/edit/suspend shops, manage contact details and open their workspace.
- View/edit accounts; set shop owner/staff roles; disable/enable accounts; revoke sessions; email password links. Your administrator cannot be disabled from these controls.
- Review appointments across shops; export the complete appointment list and account list.
- Record manual shop invoices in GBP, with sequential invoice numbers, description, total and due date. Preview the PDF, issue/email it, mark payment received or void an unpaid invoice. Issued invoice totals are immutable. PDFs use your saved payment instructions. This version does not collect card payments, calculate tax, automate recurring subscriptions or issue credit notes. Invoice adjustments require a void/new draft before payment or a separate accounting process after payment.
- SMTP settings, test emails, individual-shop or confirmed all-owner notices, message bodies and delivery states, failed delivery retry/cancel controls.
- Anonymise a bride’s profile, private notes, related emails and favourites. Appointment dates remain as unnamed records. Backups already downloaded are unaffected. Review/cancel any retained future appointments separately.
- Activity history, full CSV exports, service health/version and complete on-demand backup download.
- Your own password change requires your current password and signs out all devices. “Forgot password” requires working email; if SMTP cannot be used, use the local recovery utility below.

Bride privacy requests are handled through the shop or administrator in this release. Automatic self-service account deletion, threaded two-way conversations, SMS delivery, push notifications, card payments, recurring invoices and connected Android sign-in are not included. Shop-to-bride email composition and whole-boutique appointments are included in 1.2.0. See FEATURE-COVERAGE.md for the studio workflows. Staff and bride private views are implemented; this is no longer the local demo. A broader privacy policy, billing terms and an external security review should be completed before a general public launch.

## Backups and restore

**System & backups → Download full backup** creates and verifies a consistent SQLite snapshot with uploaded images and the matching encryption key. The temporary download archive is removed after delivery. Daily verified backups are now enabled by default at **03:00 UK time**, keeping **14 scheduled copies**, with settings in the same admin section. Pre-upgrade snapshots and downloads are separate from scheduled retention.

Use **Verify backup recovery now** to restore a fresh copy into a private temporary directory and check its integrity, references, uploaded images, file hashes and stored email credential decryption. It does not replace live data. The update script runs this check on the actual NAS after the upgraded app starts. The full restore procedure, CLI tools and limitations are in [RECOVERY.md](RECOVERY.md). Retain TrueNAS snapshots and an off-server copy; the app does not configure NAS snapshot tasks remotely.

## Local administrator recovery

If you forget the password and email recovery is unavailable, you can generate a one-use administrator password link inside the container:

```sh
docker exec -it bridebook2026-app python -m app.recover
```

It requires an interactive terminal with local Docker access, invalidates existing admin sessions/password links, records a recovery event, and prints a private link for your own use. Open it and set your new password. It never sets a default password. Local Docker/server administrators already have access to the database; restrict that access. The link expires after one hour.

## Validation and known deployment limits

Run the service tests with Python 3.12:

```sh
python -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest -q
```

Browser tests use Playwright (`npm install --no-save playwright` and `npx playwright install chromium`). Run `python tests/run_browser.py`; it starts a disposable local test instance, creates its QA account, runs the browser checks and removes the test data. Do not use browser-test credentials on a real deployment. See `VALIDATION.md` for the exact checks run for this release.

No TrueNAS, DNS, proxy or email account has been changed by building this package. Docker is unavailable in the build environment, so the container image must be built and checked in Dockge on your server. Real SMTP delivery requires your own settings and a test to your inbox. The previously supplied Android APK stays offline until a new connected client is built and signed after this domain is operational.

## Staff availability in 1.2.0

In Boutique settings, open **Working hours, breaks & time off**. Every owner/stylist initially follows the boutique hours to preserve existing behaviour. Uncheck that option to set an individual working week, shift and optional break. Add whole-day holidays or partial-day blocks separately. Existing conflicting visits prevent the change until they are moved/reassigned. The day diary shades unavailable staff periods, and the public form uses the same booking rules.

**Move upcoming visits** checks the replacement’s availability for all active future visits inside one transaction. It keeps original dates, durations, fitting areas and statuses. If any move conflicts, none are saved. Successful changes queue notices to the brides. The administrator must keep at least one active owner per boutique and must resolve future staff bookings before disabling the assigned account.
