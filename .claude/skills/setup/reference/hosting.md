# Where the watcher runs

The watcher (`python -m watcher`) is one small Python process with a SQLite database. It polls all day, so it needs a machine that stays on, a persistent folder mounted at `/data`, and a public HTTPS address if tailoring runs anywhere other than the same machine. It needs about 256 to 512 MB of memory and no browser.

Ask which they'd like. If they have no preference, recommend Railway or Fly.io for the least upkeep, or Docker on a machine they already run.

## Secrets (every host)

Generate two tokens and keep them out of the chat log: have the person run `python3 -c "import secrets; print(secrets.token_urlsafe(32))"` twice, or generate and set them straight into the host with its CLI. Then set, on the host:

- `WATCHER_API_TOKEN`: full access (status, applications). Only the person and their own tools use it.
- `BATCH_API_TOKEN`: what the tailoring runner uses. It opens the batch routes and nothing else.
- `TSENTA_TOKENS`: see tsenta.md step 7.
- Alert variables from alerts.md, and `TAILOR_MODE` from tailoring.md.

`.env.example` lists every variable with a one-line note.

## Railway

1. The person signs up at railway.com and installs the CLI (`npm i -g @railway/cli`, then `railway login`).
2. In the repo: `railway init` (new project), then `railway add --service watcher` if asked, and `railway link`.
3. Add a volume mounted at `/data` (`railway volume add --mount-path /data`).
4. Set the variables (`railway variables --set NAME=value`; for `TSENTA_TOKENS` use `--set-from-stdin`).
5. Connect the GitHub repo in the service's settings so a push to `main` deploys, or run `railway up`. `railway.json` already sets the start command and the `/health` check.
6. Generate a public domain (`railway domain`) and note it: it is `WATCHER_URL` for the tailoring runner. Set `public_url` in `watcher/config/watcher.yaml` to it too, with `https://` in front, so emails about an employer's request carry a "mark it done" link.

## Fly.io

1. The person installs flyctl and runs `fly auth login`.
2. Edit `app` in `fly.toml` to a name of their own, then `fly launch --no-deploy --copy-config`.
3. `fly volumes create watcher_data --size 1`.
4. `fly secrets set WATCHER_API_TOKEN=... BATCH_API_TOKEN=...` and the rest; `fly secrets set TSENTA_TOKENS="$(cat ~/.config/job-watcher/tsenta.json)"`.
5. `fly deploy`. The address is `https://<app>.fly.dev`.

## Docker on a server or a computer that stays on

1. Copy `.env.example` to `.env` and fill it in (the file is git-ignored).
2. `docker compose up -d --build`. The data lives in the `watcher-data` volume.
3. For a public address (needed when tailoring runs elsewhere), put it behind a reverse proxy with HTTPS (Caddy is simplest) or a tunnel such as Cloudflare Tunnel or Tailscale Funnel. A watcher on a home computer only works while that computer is awake.
4. To update: `git pull && docker compose up -d --build`.

## Any other host (Render, a VPS without Docker)

Run `pip install -r requirements.txt && python -m watcher` with the variables set, `WATCHER_DB`, `WATCHER_FILES` and `TSENTA_TOKEN_PATH` pointing into a persistent folder, and `PORT` set to the port the host routes to. The health check is `GET /health`. Don't use a host that sleeps idle services.

## Check it

- `curl https://<address>/health` answers `ok`.
- `curl -H "Authorization: Bearer $WATCHER_API_TOKEN" https://<address>/v1/status` shows boards, postings and feeds. Read it for the person in plain words; don't paste the token into chat.
- Redeploys: changing a file under `watcher/`, `profile/` or `data/` needs a redeploy (a push, `fly deploy`, or `docker compose up -d --build`). Check `/v1/status` shows `batch_in_flight` as null before a redeploy, so a tailoring batch isn't cut off.
