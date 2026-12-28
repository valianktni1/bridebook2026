# Ivory Bridal trial reminders

The existing trial stays free for 30 days. The seven-day check-in is retained. During the last 72 hours, the owner sees a dismissible reminder when opening a workspace page, plus a link to review the plan. The reminder can be dismissed for 24 hours on that device. Staff and brides do not receive subscription alerts.

## On the server

Use the existing TrueNAS update procedure and keep the existing environment and data volume. The new tables are additive. Check the health endpoint for 2.0.1 after updating. The mail worker schedules reminders every 15 seconds. Keep SMTP enabled and the push worker running. Until Stripe is configured, the link takes the owner to the existing manual continuation request and no charge can be started.

Under **Trials & continuation**, use **Offer app notifications** for a boutique if app alerts are unavailable. Each person installs the app, opens it from the home screen and chooses **App & notifications → Enable notifications**. Use **Send a test** on your own test boutique. Team members can choose enquiry, booking and cancellation alerts. Only owners see trial alerts.

The trial reminder goes to opted-in installed devices with a current session. Browser-only use, quiet hours, a disconnected device and disabled notifications use email. The email link continues to the correct shop’s plan after sign-in. The mail worker checks for failed pushes and falls back after at most ten minutes of pending attempts. A successful push service response is acceptance, not proof the phone displayed it. Opening the plan while delivery is still pending suppresses a second reminder. Signing out or session expiry disconnects the device. Re-enable notifications after signing in again.

## Enabling monthly billing

Use an isolated Stripe sandbox and a separate local app data directory for the initial checks. Set the following in the server environment. Never commit credentials.

- `IVORY_BOUTIQUE_KEY` is a dedicated restricted platform key with read access to prices, subscriptions and expanded invoice data, plus read and create access for Checkout Sessions. The appointment payment key is independent.
- `IVORY_BOUTIQUE_PRICE` is an active Stripe price ID for one Ivory Bridal subscription at £20 GBP per month. Use a fixed per-unit licensed price.
- `IVORY_BOUTIQUE_TAX` accepts `off` or `inclusive` following the business owner’s decision. Inclusive requires an inclusive price and Stripe Tax configured with the appropriate registrations. The listed total stays £20.
- `IVORY_BOUTIQUE_LIVE` stays unset for tests. Set to `enabled` only after sandbox validation and explicit approval for live payments. Live checkout is restricted to the production hostname. Local tests use a test key and a separate public URL.

Ivory Bridal uses direct Stripe Checkout for boutique subscriptions. Each session sets `managed_payments[enabled]=false` so the seller handles tax and support, and Checkout can show the monthly renewal notice. With `--tax off`, Stripe automatic tax is off for this subscription. The Stripe account default and the separate bridal appointment payment flow stay unchanged.

The app creates a Stripe-hosted subscription checkout for a single boutique after the owner clicks the payment button. The trial deadline determines the first monthly billing date with no prorated charge. An expired trial starts on checkout. A card setup is shown separately from a paid subscription. The app retrieves payment status from Stripe even if the browser closes. Only a verified £20 payment activates continuation. A verified scheduled subscription gets up to two hours at expiry while the first invoice settles. Later collection problems raise an admin alert for review. They do not suspend an active boutique automatically. Pausing app access does not cancel a subscription. Process cancellation requests in Stripe.

### Installing a separate billing key on TrueNAS

Use a trusted HTTPS terminal or SSH connection as root. From the updated project directory, substitute the existing live £20 monthly **price ID** for `price_EXAMPLE`. Never put the API key in the command.

```sh
python3 scripts/connect-boutique.py price_EXAMPLE --tax off --new-key --verify-checkout --apply
```

Wait for **New restricted Stripe key (hidden)**. In the Stripe account that owns the price, create a dedicated live key with custom permissions. Give Prices, Subscriptions and Invoices **Read** access and Checkout Sessions **Write** access on the platform account. Paste the new restricted key only into the hidden prompt. The installer leaves the appointment key alone and refuses to overwrite an existing billing key.

With `--verify-checkout`, the installer checks read permissions, creates one unshared live Checkout Session with no shop or customer details and immediately requests its expiry. It never submits a payment. If expiry cannot be confirmed, setup stops and the unused session has a one-hour expiry. The key is saved in the private, Git-ignored Compose `.env` only after these checks succeed. The update then backs up and restarts the app and checks the running configuration. Limit access to Docker and the server environment to trusted operators.

For a read-only check of a proposed key, omit both `--verify-checkout` and `--apply`. To inspect an installed configuration, use `python3 scripts/connect-boutique.py --diagnose`. These checks do not verify actual payment collection or monthly renewals.

## Release checks

Run `python -m pytest tests -q`, `python tests/stripe_setup_smoke.py` and `python tests/advanced_smoke.py` with the repository root on PYTHONPATH. Build the three mobile trial stories with `npm run build-storybook`. The tests use simulated Stripe and push responses. Before enabling live payments, use a sandbox shop to verify the checkout total, billing date, first successful invoice, renewal and cancellation. Verify one real device and an email inbox belonging to your test boutique.

## Restart one trial after sign-in trouble

After deploying, run this once in the TrueNAS shell with the approved boutique code, exact owner sign-in email and UTC time when support last checked access. Use the real values only on the server.

```sh
docker exec bridebook2026-app python -m app.trial_credit example-boutique owner@example.org --since 2026-12-28T12:00Z
```

The first successful owner sign-in since that time starts the 30 days. If there is no such sign-in yet, the app waits for one. A reset, signup, staff login or administrator visit does not start it. The original signup date stays in the history. The new expiry controls the reminders. Check **Shops & websites** for the restart status, and **People & access** for **Sign-in help**.

The command can be repeated safely. It requires an active, matching trial owner and avoids existing billing arrangements. If the trial changes while waiting, the app flags it for review. No Stripe action or password email is triggered by this command.

### Free Advanced access

Open **Admin → Advanced enquiries**. Check the shop and contact, then choose
**Enable free Advanced trial**. For a boutique without an enquiry, prepare
a record first, leaving the manual price fields empty. The button requires
an active, unexpired free trial without a checkout or agreed price. The
expiry follows the boutique trial, including extensions. Granting access
does not start billing, send mail, or publish appointment fees. Use
**Manage free access** to stop it early. Resolve outstanding obligations first.

For a requested trial the same action is available inside the running container.
Supply the shop slug and the email shared by the original trial, current owner
and enquiry. It can be repeated without extending the trial. No customer
identifiers belong in the repository.

    python -m app.advanced_access SHOP_SLUG OWNER_EMAIL --check-prices

The optional price check only reads Stripe. If it fails the free grant remains
in place. The existing key must be able to read Prices. Advanced uses the active
monthly GBP 4000-pence price with lookup key
"ivory_bridal_advanced_monthly_gbp_40" on the same product as the existing
GBP 2000-pence Standard price. No extra environment variable is needed.

In the final three days or after expiry the owner chooses one plan. Advanced
includes Standard. A verified Stripe payment activates the selected plan.
An open session must be expired before selecting another plan. A completed
subscription blocks new checkout. Manual deals remain separate. For an
already paying subscriber, review the existing subscription with the owner
before changing terms. Self-service checkout is for conversion from trial.

Inventory and payment tools are owner-only. Fees and reminders require the
owner to review and apply settings. Online appointment fees require the
boutique's own Stripe connection. When access ends, records are retained,
Advanced tools close and dress reminders stop. Review any open orders or
balances with the boutique before it switches to Standard.
