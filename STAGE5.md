# Optional boutique payments

This feature adds three SQLite tables on startup. Use the normal TrueNAS update with a backup. No existing appointment gets a fee. Subscription invoices, the Advanced quote and its renewal price stay manual.

1. In Advanced enquiries, enable inventory for the agreed Advanced account, then enable payment tools separately. This defaults to free appointments. The preview switch alone cannot publish rules.
2. As the owner, go to Setup & branding → Your appointments (step 3). Save your appointment types first. Leave fees off, or follow Yes, set up fees. The same choices are available in Payments.
3. Review and save all five steps. In Payments, enter public payment and cancellation terms if charging, then confirm Apply settings. Only new public requests use these fees. Staff-added visits stay free. A single fee applies to future types too. New types default to free under individual pricing. Minimum paid fee is £1.
4. Turn off fees in Payments or on the appointments setup page. Existing agreements and unpaid requests stay on record. Resolve outstanding fees and plans before removing the module.

## Day to day

For manual payments, collect the money separately, then record it once in Payments. Only mark money already received. A fully paid visit follows the auto-confirm preference captured when booked. Otherwise the boutique approves it. Unpaid requests reserve their slot until handled by the shop. Reschedule using the same visit type. Cancelling a paid visit does not issue a refund.

For dress orders, existing paid amounts carry forward. Use Payments for new entries. Credits require a fully paid, eligible appointment for the same customer and are applied once by the owner. Check any existing manually recorded credits before applying. Resolve credited amounts before any refund. Process refunds externally first. Card refunds and disputes are not synchronised from Stripe. Receipts are queued emails. Configure and test SMTP before use.

The deposit is a suggestion. Instalments are dated reminders, not automatic debits. Plans cover the full unpaid amount, up to 24 future dates. Clear a plan before changing the order total. Reminders use UK dates and the existing mail worker. Missed days are not backfilled. Monitor the outbox and check for stale reminders before retrying failed messages.

## Optional Stripe Connect integration

No keys are shipped. Without Stripe, use offline collection. Only booking fees have hosted checkout. Shop owners do not enter API keys. A platform operator must connect and verify each boutique's own Stripe account outside this app. Never use a public URL slug in place of the internal shop ID.

On an isolated HTTPS staging site with a separate database, test mode accounts and controlled email delivery, supply these container environment variables using your server's secret management.

- IVORY_STRIPE_KEY — platform test secret key
- IVORY_CONNECT_SECRET — signing secret for the connected-account event destination at /stripe/connected
- IVORY_CONNECT_ACCOUNTS — JSON object mapping internal boutique IDs to verified, unique connected account IDs

Set PUBLIC_URL to the staging origin. Configure checkout.session.completed and checkout.session.expired for connected accounts. Test a payment, cancellation, duplicate delivery and expiry, and check the connected account, receipt and diary before rollout. A browser return never marks payment received. In-flight sessions lock manual changes and cancellation until the signed webhook arrives. If delivery fails, verify the transaction in Stripe and resend the event. Do not rotate mappings or secrets with outstanding sessions.

Test keys are refused on bridebook.ivorydigital.uk. Live mode additionally requires IVORY_STRIPE_LIVE=enabled and live account mappings, platform key and signing secret. Leave it off until the staging checks pass. No live Stripe or SMTP tests have been performed for this change.
