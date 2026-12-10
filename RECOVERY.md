# Backup and recovery — 1.2.0

## Automatic daily protection

The app now has a daily backup worker, on by default at **03:00 Europe/London**, keeping **14 verified scheduled copies**. Configure it in platform **System & backups**. It catches up if the app was not running at the configured time. The worker can be disabled at container level with `BACKUP_WORKER=false`; normally leave this unset or true.

Backups remain inside `/mnt/photographers_data/Bridalbookingclientdata/backups`. They contain personal data, password hashes and the encryption key that can decrypt the stored SMTP credential. Keep the dataset private. A same-server backup does not protect against loss of the whole server: retain TrueNAS snapshots and a private off-server copy. This release does not remotely configure TrueNAS snapshot tasks.

Scheduled copies are pruned only after a new copy verifies. Only `scheduled-*.zip` files are pruned; pre-upgrade archives/database snapshots and downloaded copies are separate. Allow sufficient free space for the archive, its temporary snapshot and an extracted recovery check. A failed scheduled run is shown in the admin panel and retried after at least one hour.

## What “verified” means

Every new full backup is extracted into a separate temporary folder and checked for:

- Complete SQLite database integrity and valid foreign-key references.
- The encryption key, including actual decryption of a stored SMTP credential when configured.
- Every referenced dress image.
- SHA-256 checksums for files in new backup manifests.
- Counts of shops, users, appointments, dresses and invoices.

Verification does not overwrite live records, sign users out, start an outgoing email worker, or log credentials. Temporary restored files are removed after checking. The **Verify backup recovery now** button records the result and time. The update script runs the same isolated recovery verification inside the new container on your actual NAS after its health check.

Automated release tests additionally start the application against an isolated restored dataset and verify administrator/shop sign-in, saved bride preferences and email credential recovery. This is not a destructive restore of your live NAS dataset.

## Shell tools

Create a private full archive inside the container:

```sh
docker exec bridebook2026-app python -m app.backups create
```

Run a fresh isolated recovery verification:

```sh
docker exec bridebook2026-app python -m app.backups check
```

Verify an existing trusted archive (use the actual printed file name):

```sh
docker exec bridebook2026-app python -m app.backups verify /data/backups/ACTUAL-BACKUP.zip
```

Stage a trusted archive into a NEW review directory, without touching live data:

```sh
docker exec bridebook2026-app python -m app.backups stage /data/backups/ACTUAL-BACKUP.zip --output /data/backups/review-restore
```

The stage command refuses an existing destination and rejects archive traversal paths, symbolic links and unexpected files. It does not apply a restore. Once review is complete, remove that specific review directory privately; do not leave a second copy of credentials lying around.

## Applying a disaster restore

1. Stop the `bridebook2026` stack in Dockge. Keep a private TrueNAS safety snapshot/copy of the current client dataset before changing any data.
2. Stage and verify your trusted backup in a separate location. Never unzip it directly over the live database. If the normal container is unavailable, use a trusted offline environment with the same source and dependencies.
3. While the service is stopped, move the current `bridebook.sqlite3`, its `-wal`/`-shm` files, `secret.key` and `uploads` into the private safety location. Do not merge an old database with newer WAL files or a different encryption key.
4. Copy the verified `bridebook.sqlite3`, matching `secret.key` and complete `uploads` directory into the client data dataset. Retain or restore access for UID/GID 568 and private permissions. Do not copy a bootstrap token from another installation.
5. Start the app with `MAIL_WORKER=false` and `BACKUP_WORKER=false` temporarily in your existing Dockge configuration. This prevents restored old queued messages being sent before review. Check `/health`, sign in with the restored account password, inspect shops/bookings, and check the restored email configuration. A newer app may apply its additive schema upgrade automatically.
6. Review the restored outbox before enabling email. Already-delivered messages can be queued in an older backup; cancel duplicates in the admin panel. Restore `MAIL_WORKER=true` and `BACKUP_WORKER=true`, recreate the service, then send one email test and create a fresh verified backup.

An automatic restore over a failing live service is deliberately not attempted: it could erase bookings created after the backup. Keep the previous image and safety snapshot until the restored service has been checked.
