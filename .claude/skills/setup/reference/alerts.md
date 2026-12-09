# Alerts

The watcher tells the person about: applications sent (batched, every `email_every_s`), reach-list roles and interview mail (at once), problems that need them (Tsenta signed out, quota used up, a batch failing), and a daily digest at `digest_hour`. Alerts carry company, title, status and a link, never personal data.

Ask how they want to hear. Any one works; they can combine Gmail with a push option.

## Slack or Discord

Set `ALERT_WEBHOOK_URL` to an incoming webhook: in Slack, an app with Incoming Webhooks turned on for a channel; in Discord, Channel settings → Integrations → Webhooks. The person creates it and pastes the URL into the host themselves. When it is set, it takes the place of ntfy.

## Phone pushes with ntfy

1. The person installs the ntfy app and subscribes to a topic name that's hard to guess (anyone who knows the name can read it).
2. Set `NTFY_TOPIC` to that name. Cloud hosts share outgoing addresses, so anonymous ntfy.sh quotas can run out: an ntfy account's access token in `NTFY_TOKEN` gives them their own quota.

## Email through Gmail

Many hosts block outgoing SMTP, so the watcher sends through Gmail's API with a send-only token.

1. The person creates a Google Cloud project, enables the Gmail API, sets up the OAuth consent screen (External, then "Publish app" so the token doesn't expire after 7 days), and creates an OAuth client of type "Desktop app". They download its JSON.
2. They run `python3 tools/watcher/gmail_oauth.py ~/Downloads/client_secret_XXXX.json` on their own computer and allow "Send email on your behalf". Add `--railway` to set the variables on a Railway service directly.
3. It saves `GMAIL_CLIENT_ID`, `GMAIL_CLIENT_SECRET` and `GMAIL_REFRESH_TOKEN` to `~/.config/job-watcher/gmail.env`. Set those three plus `ALERT_EMAIL` (the Gmail address alerts come from and go to) on the host.
4. With email on, the batched summary and the digest go by email, and urgent items go at once.

## Knowing it's alive

Optional: a free healthchecks.io check, with its ping URL in `HEALTHCHECK_URL`. The watcher pings it every loop, and healthchecks.io emails the person when the pings stop.
