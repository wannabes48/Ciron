# Deploying Ciron

One Linux server (Ubuntu 24.04, 2 vCPU / 4 GB RAM is plenty to start) runs everything with Docker:
PostgreSQL, Redis, the API (HTTP + WebSockets), a job worker, nginx with a wildcard certificate, and nightly
database dumps.

## 1. DNS

Point both records at the server's public IP:

| Name | Type | Value |
|---|---|---|
| `ciron.co.ke` | A | server IP |
| `*.ciron.co.ke` | A | server IP |

Every shop is then reachable at `<shop>.ciron.co.ke` without further DNS changes.

## 2. Wildcard certificate

Wildcard certificates need a DNS challenge. With Cloudflare DNS:

```bash
sudo apt install certbot python3-certbot-dns-cloudflare
echo "dns_cloudflare_api_token = <token with DNS edit rights>" | sudo tee /root/cloudflare.ini
sudo chmod 600 /root/cloudflare.ini
sudo certbot certonly --dns-cloudflare --dns-cloudflare-credentials /root/cloudflare.ini \
  -d ciron.co.ke -d '*.ciron.co.ke'
```

Certbot renews automatically; add `docker compose restart web` as a deploy hook
(`/etc/letsencrypt/renewal-hooks/deploy/ciron.sh`). Other DNS providers have similar certbot plugins.

## 3. Configure

```bash
git clone <repo> /opt/ciron && cd /opt/ciron
cp backend/.env.example backend/.env
```

Edit `backend/.env`:

- `SECRET_KEY`, `FIELD_ENCRYPTION_KEY`: two different long random strings (`openssl rand -base64 48`).
  **Never change `FIELD_ENCRYPTION_KEY` later**: shops' M-Pesa, eTIMS and SMS keys are encrypted with it.
- `DEBUG=0`, `ALLOWED_HOSTS=.ciron.co.ke,ciron.co.ke`, `CIRON_ROOT_DOMAIN=ciron.co.ke`
- `PUBLIC_BASE_URL=https://ciron.co.ke` (Safaricom posts payment confirmations here)
- `POSTGRES_PASSWORD=<random>` (also used by docker compose)
- Email: SMTP settings (`EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend`, host, user, password)
- Billing: `PLATFORM_PAYBILL`, `PLATFORM_BILLING_TOKEN=<random>`

## 4. Start

```bash
docker compose --env-file backend/.env up -d --build
docker compose exec api python manage.py create_platform_admin <your-username> --email you@example.com
```

Sign in to the platform console at `https://ciron.co.ke/platform/login` (no shop address).

## 5. Ciron's own paybill (subscriptions)

Register the C2B confirmation URL for Ciron's paybill on the Daraja portal or API:

- Confirmation: `https://ciron.co.ke/api/hooks/billing/<PLATFORM_BILLING_TOKEN>/`
- Validation: same URL

Shops pay with their shop address (e.g. `mamanjeri`) as the account number and their plan is extended
automatically. Payments that cannot be matched can be recorded by hand in the platform console.

## 6. Each shop's own M-Pesa and eTIMS

Shops enter their own Daraja keys (Settings › M-Pesa) and press **Register paybill/till address**; payments go
straight to the shop. eTIMS (Settings › KRA eTIMS) needs the shop's OSCU device serial from KRA; pressing
**Initialise device** fetches the communication key. Sandbox first, then switch to Live.

## Frontend on Cloudflare (optional, recommended)

The React app can be served from Cloudflare's edge instead of the server's nginx. A Worker
(`frontend/wrangler.jsonc`, `frontend/worker/index.js`) serves the built files on `ciron.co.ke` and every
`<shop>.ciron.co.ke`, and forwards `/api`, `/ws`, `/media`, `/admin` and `/static` to the server at
`api.ciron.co.ke`. The browser stays on one origin, so CORS, logins and the live WebSocket work unchanged.

1. **DNS** (Cloudflare dashboard › DNS): `ciron.co.ke`, `*.ciron.co.ke` and `api.ciron.co.ke`, all A records to the
   server IP and all **Proxied** (orange cloud). Worker routes only run on proxied records.
2. **SSL/TLS** › Overview: **Full (strict)**. The server's Let's Encrypt wildcard certificate (step 2) already
   covers `api.ciron.co.ke`; a Cloudflare Origin Certificate also works.
3. **Network**: WebSockets on (default).
4. **Deploy** from your machine or CI:

   ```bash
   cd frontend
   npx wrangler login          # once; in CI set CLOUDFLARE_API_TOKEN (Workers Scripts + Workers Routes edit)
   npm run deploy              # vite build && wrangler deploy
   ```

   `VITE_ROOT_DOMAIN` comes from `frontend/.env.production`; the backend address is `API_ORIGIN` in
   `wrangler.jsonc`. Local check before deploying: `npm run cf:dev`.
5. **Safaricom callbacks**: set `PUBLIC_BASE_URL=https://api.ciron.co.ke` and use that host for the billing
   confirmation URL in step 5. (The shop domains also work, through the Worker.)

The server still runs the `web` (nginx) container as the reverse proxy for `api.ciron.co.ke`; its copy of the
app is simply no longer what visitors get. Frontend updates are now just `npm run deploy`; no server rebuild.

## Operations

- **Logs**: `docker compose logs -f api worker`
- **Database backups**: `deploy/backups/ciron_YYYYMMDD_HHMM.dump`, 14 days kept. Copy them off the server
  (e.g. `rclone` to object storage) daily. Restore: `pg_restore -h db -U ciron -d ciron --clean --if-exists <file>`.
- **Per-shop export**: owners download their own ZIP in Settings › Backup.
- **Updates**: `git pull && docker compose --env-file backend/.env up -d --build` (migrations run on start).
- **Scaling**: raise `WEB_WORKERS`, move PostgreSQL to a managed service, put media on object storage.
