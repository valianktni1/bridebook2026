# Mark’s boutique trial — version 1.2.0

Use **Marks Boutique** with invented customers and your own test email address. Update from the TrueNAS host root terminal:

```sh
cd /mnt/apps/Bridalbookingapp &&
git pull --ff-only origin main &&
bash scripts/update-truenas.sh
```

The existing Compose/image tag remains compatible. Do not replace your client dataset or repeat first-time setup. Wait for version 1.2.0 and the recovery result `"status": "verified"`. The script stops with a message if the build, backup, health or recovery check fails.

1. Open https://bridebook.ivorydigital.uk/shop/marks-boutique and sign in as that shop. Your admin session should stay separate.
2. In **Boutique settings → Working hours, breaks & time off**, open a stylist. Uncheck **Follow boutique opening hours**, set their working days/shift and an optional lunch break. Save. Add one future holiday with no existing visits.
3. Open **Appointment diary → Day** for that stylist. Unavailable periods are shaded. Check the public `/book/marks-boutique` form: the stylist’s lunch, days off and holiday must not be bookable, while other available stylists remain bookable.
4. Make an appointment with your test email. Confirm it, change its stylist/time, save preparation notes, then refresh. Confirm the expected emails arrive and favourites/preparation remain saved.
5. Try time off that overlaps the visit. The change should be refused and the existing visit retained. Use the diary to move that visit, or **Move upcoming visits** to hand over all future visits to another available stylist.
6. In platform **People & access**, try disabling a booked stylist. It must ask for reassignment first. Try demoting/disabling the only active owner: it must require another active owner first.
7. Export the bride list from the shop. Check budget, size, style, source, address, journey and favourite dresses. Export appointments and check preparation/shortlist columns. Platform **System & backups** has the complete exports too.
8. In **System & backups**, check the recovery result and daily schedule. The default is **03:00 UK time, keeping 14 verified daily copies**. You can change or disable it. Download a private backup and keep an off-server copy.

Use only test emails for the trial: reassignment, cancellation and booking actions queue real messages through your saved SMTP configuration. The public Facebook demo URL is unchanged.
