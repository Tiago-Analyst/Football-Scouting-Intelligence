# Transactional email: setup and operation

Registration, address confirmation and password reset send mail through
[Resend](https://resend.com). Until it is configured, none of them work and
registration stays closed; signing in is unaffected.

Provider facts below were read from Resend's documentation in December 2026.
Check them again when you set it up: this file does not update itself.

## What you need to do

1. **Create a Resend account.**
2. **Have a domain you control.** A `*.vercel.app` address cannot be used to
   send: you cannot add DNS records to it. Resend recommends a sending
   subdomain, such as `mail.yourdomain`. `onboarding@resend.dev` is for testing
   only.
3. **Add the domain in Resend** and copy the SPF and DKIM records it shows into
   your DNS exactly. They are specific to your account, so none are listed here.
   Wait until Resend marks the domain verified.
4. **Add a DMARC record** on `_dmarc`, starting in monitoring mode:
   `v=DMARC1; p=none; rua=mailto:<an address you read>`.
5. **Leave open and click tracking off** (the default). Click tracking would
   rewrite the single-use links.
6. **Create an API key** with the narrowest permission offered (sending only),
   restricted to that domain.
7. **On Render** (backend service), set:

   | Variable | Value |
   |---|---|
   | `RESEND_API_KEY` | the key from step 6 |
   | `EMAIL_FROM` | e.g. `Football Recruitment Intelligence <no-reply@mail.yourdomain>` |
   | `APP_PUBLIC_URL` | the website's origin, e.g. `https://football-scouting-intelligence.vercel.app` (no path) |
   | `EMAIL_REPLY_TO` | optional: an address you read |
   | `CALLER_TOKEN` | already set, per the owner |

8. **On Vercel**, nothing new. `CALLER_TOKEN` is the only related variable.
   Never give an email credential a `NEXT_PUBLIC_` name.
9. **Verify your own account first.** Sign in, open Account, send the
   confirmation email, and open its link while signed in.
10. **Test with that account**: "Forgot your password?", the reset link, signing
    in with the new password.
11. **Only then** set `REGISTRATION_OPEN=true` on Render, and register one
    address of your own that has no account.
12. **Optionally** set `REQUIRE_VERIFIED_EMAIL=true`, after step 9. Before it,
    your own shortlists would be closed to you until you confirmed.

To close registration again, set `REGISTRATION_OPEN=false`.

## Existing accounts

Accounts created before email verification are marked unverified. Nothing about
them is deleted or signed out. Their owner verifies by signing in **and**
opening the emailed link. Password reset is not available to an unverified
account: holding an address is not evidence of owning what is saved under it. An
unverified owner who has also forgotten the password has no self-service route.

## Behaviour

| | |
|---|---|
| Confirmation and registration links | 24 hours (`EMAIL_VERIFICATION_TOKEN_TTL`) |
| Reset links | 60 minutes (`PASSWORD_RESET_TOKEN_TTL`) |
| Expired or used links kept | 24 hours after expiry |
| Throttle counts kept | 15 minutes |
| Expired sessions kept | 14 days after expiry |
| Cleanup | hourly, inside the API; logs `auth_cleanup` |

Links are single use, stored only as a hash, and travel in the URL fragment.
A send is retried once; after that the person asks again. Failures log
`email_send_failed` with the error type, never the address or the link.

The page and email texts state 24 hours and 60 minutes. The emails follow the
variables above; the page texts do not, so change both together.

## Trying it locally

In `.env`:

```
REGISTRATION_OPEN=true
EMAIL_PROVIDER=outbox
APP_PUBLIC_URL=http://localhost:3000
```

Messages are written to `.email-outbox/` as JSON instead of being sent.
Production refuses this provider.

Resend also offers test recipients (`delivered@resend.dev`,
`bounced@resend.dev`) for checking a real configuration.

## Before announcing the site

Email: provider configured; domain verified; confirmation and reset tested with
real delivery; your account verified; registration deliberately opened.

Not addressed by any of this, and still open: FootyStats and Transfermarkt
terms of use; terms of use for the site; a legal review of the privacy notice,
including the transfer to a processor in the United States; a tested database
restore; uptime monitoring; load testing.
