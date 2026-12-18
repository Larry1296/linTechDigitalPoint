# Deployment (DigitalOcean)

The live site runs on one DigitalOcean Droplet with Docker. Every push to `main` that passes CI deploys itself, so
development carries on as usual and only tested changes reach customers.

```
GitHub: push to main ──► CI (tests, lint, build) ──► Deploy workflow: build images ──► Droplet: pull, migrate, restart
```

On the Droplet (`/opt/lintech`, from `deploy/docker-compose.yml`):

| Container | What it does |
|---|---|
| `web` | Caddy: serves the React app, gets and renews the HTTPS certificate, passes `/api`, `/platform-admin`, `/media`, `/static` and `/healthz` to the app |
| `app` | Django under Gunicorn. Applies new migrations each time it starts |
| `db` | PostgreSQL 17. Data in the `db` volume |
| `backup` | A compressed database copy every night at 02:00, the last 14 kept in the `backups` volume |
| `scheduler` | Jobs the app runs by itself: every 6 hours it checks whether money market fund rates (CIC's) are due, and reads them once a day (the app also does this by itself) (`docker compose logs scheduler`; `docker compose exec app python manage.py refresh_fund_rates --force` to look now) |

Uploaded logos and product photos live in the `media` volume, so they survive every deploy.

## Going live: once

### 1. The Droplet and the domain

1. In DigitalOcean create a Droplet: **Ubuntu 24.04**, **Basic, 2 GB RAM** (about $12/month; 1 GB is too small for
   the AI chat and image uploads together), region **Frankfurt** or **London** (closest to Kenya), with your SSH key.
   Turn on **weekly backups** in the Droplet settings: a second safety net besides the nightly database copies.
2. At your domain's DNS, add an **A record** for the site (e.g. `app.example.co.ke`) pointing to the Droplet's IP.
3. From this computer, set the server up (Docker, firewall, swap, the `deploy` user):

   ```bash
   ssh root@DROPLET_IP 'bash -s' < deploy/server-setup.sh
   ```

### 2. The live settings

1. Make the secrets (run each and keep the output):

   ```bash
   python3 -c "import secrets; print(secrets.token_urlsafe(50))"       # SECRET_KEY, DB_PASSWORD, MPESA_CALLBACK_TOKEN
   python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"   # FIELD_ENCRYPTION_KEY
   ```

2. Copy `deploy/.env.production.example` to the server as `/opt/lintech/.env`, fill it in, and lock it down:

   ```bash
   scp deploy/.env.production.example deploy@DROPLET_IP:/opt/lintech/.env
   ssh deploy@DROPLET_IP 'chmod 600 /opt/lintech/.env && nano /opt/lintech/.env'
   ```

   `SITE_DOMAIN` is the one address that matters: allowed hosts, trusted origins, receipt links and the M-Pesa
   callback address all follow from it. Keep `FIELD_ENCRYPTION_KEY` safe and never change it: it encrypts each
   business's saved M-Pesa keys.

### 3. Let GitHub deploy

1. Make a key pair just for deploying (no passphrase), and let it into the server:

   ```bash
   ssh-keygen -t ed25519 -f ~/.ssh/lintech_deploy -N "" -C "github-deploy"
   ssh-copy-id -i ~/.ssh/lintech_deploy.pub deploy@DROPLET_IP
   ```

2. In GitHub → the repository → **Settings → Secrets and variables → Actions**, add:
   - `DEPLOY_HOST`: the Droplet's IP
   - `DEPLOY_USER`: `deploy`
   - `DEPLOY_SSH_KEY`: the whole content of `~/.ssh/lintech_deploy` (the private key)
3. Push to `main` (or **Actions → Deploy → Run workflow**). The first run takes a few minutes; it ends with
   `Live: <commit>`. Open `https://SITE_DOMAIN`.

### 4. The platform owner account, and your existing records

- **Starting empty:** make the platform owner account:

  ```bash
  ssh deploy@DROPLET_IP 'cd /opt/lintech && docker compose exec app python manage.py createsuperuser'
  ```

- **Bringing the records kept on this computer** (businesses, products, sales, chama, uploaded photos): after the
  first deploy, run once. It replaces the live database, and asks first:

  ```bash
  deploy/copy-local-data.sh deploy@DROPLET_IP
  ```

  Your accounts and passwords come with it. Businesses' saved M-Pesa keys only carry over if the server uses the same
  encryption key as this computer; otherwise owners enter them again in Settings → M-Pesa payments.

### 5. M-Pesa and email

- **M-Pesa callbacks** go to `https://SITE_DOMAIN/...` automatically (subscriptions, and each business's prompts at
  the till). Safaricom needs https on a real domain, so this works once step 1's DNS and certificate are in place.
- **Subscriptions by M-Pesa:** fill in the platform's own Daraja keys in `.env` and set `MPESA_MODE=production`.
- **Email** (password resets, emailed receipts): fill in the SMTP settings in `.env` (e.g. Zoho Mail, Brevo,
  Mailgun or Gmail with an app password). After any change to `.env`:

  ```bash
  ssh deploy@DROPLET_IP 'cd /opt/lintech && docker compose up -d'
  ```

## Developing while live

Work exactly as now. The rules that keep the live site safe:

1. **Work on a branch for anything big**, push it, and open a pull request: CI runs on it without deploying. Merge to
   `main` when it is green. Small, safe fixes can go straight to `main`; CI still has to pass before they deploy.
2. **Run the tests before pushing** (`cd server && venv/bin/python -m pytest`, `cd client && npm test`). A red CI never
   deploys, and the live site keeps the last good version.
3. **Migrations must work with the code already running**, because the app migrates as it starts:
   - adding a table or a nullable column, or one with a default: always fine;
   - renaming or removing a column: first deploy code that no longer uses it, then remove it in a later deploy;
   - never edit a migration that has already been deployed: add a new one.
4. **Secrets and settings live only in `/opt/lintech/.env`** on the server, never in the repository.
5. **Use your local data for development**. The live database is customers' real records: never point a local
   setup at it.

### Rolling back

**Actions → Deploy → Run workflow**, with **Commit** set to the last good commit's id (from the commit list). That
deploys that commit's code again. Migrations are not undone, so a rollback across a migration only works when the
migration was additive (rule 3).

## Running the live site

```bash
ssh deploy@DROPLET_IP
cd /opt/lintech
docker compose ps                          # what is running
docker compose logs -f --tail 100 app      # the app's log (errors show here)
docker compose logs -f web                 # requests and certificate renewals
docker compose restart app                 # restart the app
docker compose exec app python manage.py shell    # a Django shell on live data: careful
```

### Backups

Nightly copies are in the `backups` volume. List them, and copy the newest to this computer (keep copies off the
server too):

```bash
ssh deploy@DROPLET_IP 'cd /opt/lintech && docker compose exec backup ls -lh /backups'
ssh deploy@DROPLET_IP 'cd /opt/lintech && docker compose exec -T backup sh -c "cat \$(ls -1t /backups/*.dump | head -1)"' > lintech-latest.dump
```

To restore one (replaces the live database):

```bash
cd /opt/lintech && set -a && . ./.env && set +a
docker compose stop app
docker compose exec -T db dropdb -U "$DB_USER" --force "$DB_NAME"
docker compose exec -T db createdb -U "$DB_USER" "$DB_NAME"
docker compose exec -T backup pg_restore -h db -U "$DB_USER" -d "$DB_NAME" --no-owner /backups/lintech-YYYYMMDD-0200.dump
docker compose up -d app
```

### Health

`https://SITE_DOMAIN/healthz` answers `{"ok": true}` while the app is up and reaching its database. Point an uptime
monitor at it (DigitalOcean Uptime, or UptimeRobot, free) to get an email if the site goes down.

### Music and video downloads (cyber desk)

`yt-dlp`, `deno` and `ffmpeg` come with `pip install -r requirements.txt`; nothing is installed by hand. Files stay in the
server's temporary space only until the page has saved them. YouTube often refuses servers in data centres ("Sign in to
confirm you're not a bot"). The page then
offers **Use this computer**: the same `media_worker.py`, run on the person's own computer, downloads through their own
line. It is set up once on each computer and starts with it; inside Windows (WSL) a shortcut in the Windows Startup folder
starts Linux at sign-in and keeps it open, because Windows otherwise closes it with the last terminal.

Once an owner or administrator has set up such a computer, the page links it to the business by itself, and every other
device (phones included) downloads through it with nothing to set up: the program asks the API for work every 3 seconds,
downloads on its own line and sends the files back through the server. It must be on and online; otherwise the server
tries by itself. A computer linked by the platform owner does this for every business without a running one of its own.
The jobs are folders on the server's disk, so this needs one server instance, as the downloads did before. Links are
`tenancy.DownloadComputer`; "Stop that" on the page removes them.

To make the server itself work, set one of these on it:

- `YTDLP_COOKIES`: the path of a cookies.txt file (on Render, a Secret File such as `/etc/secrets/cookies.txt`). Use a
  YouTube account made for this only: YouTube may block an account used this way.
- `YTDLP_PROXY`: the address of a proxy on an ordinary home or office line.

**Recording to MP3**, on the same page, needs neither the server nor that program: the browser reads the recording from the
disk and makes the MP3 itself (`recordingMp3.js`, with `mediabunny`), so nothing is uploaded. It needs Chrome or Edge.

When YouTube changes and downloads stop working, deploy again with the build cache cleared: it takes the newest yt-dlp.
