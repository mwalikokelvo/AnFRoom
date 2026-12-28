# Tip ledger + free entitlements — RevenueCat study, Dec 27 2026

**Outcome:** an original, functioning tip/entitlement ledger
(`kevoroom/tip_ledger.py`) that proves in code what the apps promise:
everything is free/ad-free, nothing is locked, tips are voluntary and
unlock nothing. No RevenueCat account, SDK, code, or look is used.

## Primary study (revenuecat.com, checked Dec 27 2026)

- **Pricing:** Pro is $0 up to $2,500 monthly tracked revenue (MTR),
  then 1% of the month's tracked revenue ($25 at $2,500); months
  under the threshold are free again. Enterprise is negotiated.
  MTR is USD, before the platform cut, and includes paid
  subscriptions, renewals, and one-time purchases. A card is
  optional at signup, but at $2,500 MTR without one, parts of the
  product become unavailable.
  https://www.revenuecat.com/pricing
- **Model:** a purchased Product unlocks an Entitlement (an access
  level); Offerings group Packages (equivalent products across
  platforms) for display and enable Paywalls, Experiments, and
  Targeting. Paywalls can be soft (dismissible) or hard (access only
  with a chosen entitlement).
  https://www.revenuecat.com/docs/projects/configuring-products
  https://www.revenuecat.com/docs/offerings/overview
  https://www.revenuecat.com/docs/playbooks/guides/hard-paywall
  https://www.revenuecat.com/docs/playbooks/guides/freemium
- **Not a payment processor:** Apple, Google, Stripe, or another
  provider still charges the user and pays the developer; store
  commissions and developer-account fees (Apple/Google) are separate
  from RevenueCat's 1%. Web selling uses RevenueCat Billing (Stripe
  gateway, developer is merchant of record), Stripe Billing, or
  Paddle Billing (Paddle is merchant of record), each with its own
  fees/tax duties.
  https://www.revenuecat.com/pricing
  https://www.revenuecat.com/docs/web/overview

## Claims vs reality for these apps

"Free to start" is real but conditional: the meter runs on gross
tracked revenue before the store cut, and the whole product exists
to lock features behind purchases. That is the opposite of the
standing rule here (free, ad-free, nothing locked ever, tip jar
only), and store distribution itself needs paid developer accounts.
Adopting it would add a vendor, a meter, and a paywall shape to
collect voluntary tips that an external tip jar already handles.
Verdict: study the pattern, invert it, build original.

## What was built (original, local, owner-only)

- Feature registry seeded with the room's surfaces, every one
  `access: free`; `tip_entitlement_create` registers new features
  free and **refuses** any paid/locked/requires-tip/price shape.
- `tip_check_access` answers allowed for every feature with or
  without a tip; snapshot/receipt report `locked_count: 0` and
  `tip_changes_access: false`.
- Tip records: manual entry + all-or-nothing CSV import (junk rows,
  decimal/sign amounts, unknown columns, bad dates refused; nothing
  partial lands). Duplicate tips dedupe by external reference or
  full-record fingerprint; the same reference with different money
  is a conflict, refused.
- Supporter thanks list is opt-in only, anonymous never listed,
  amounts never shown there. CSV export guards spreadsheet formula
  injection. Receipt is a SHA-256 over the canonical snapshot.
- Tip jar link is labelled in UI and API: voluntary, opens
  externally, unlocks nothing, no in-app payment claimed. A record
  here is owner bookkeeping, not a processor receipt.
- All reads/writes owner-only; every text field secret-scanned;
  empty by default; tables included in room export.

## Honest limits

Manual/CSV records only: no processor sync, no refund/chargeback
tracking, no tax handling, no multi-user supporter accounts.
Device behaviour UNVERIFIED until installed and used; CI status is
named in the PR (queued checks are not green).
