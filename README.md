# ContactLens (study build)

A Chrome extension plus a FastAPI backend. On a profile page, the extension reads the person's
name, company and profile URL. The backend returns a work email and mobile number, and charges
credits only when it finds one. The design doc explains every decision.

- **Email:** pattern inference, then an optional MX / catch-all / SMTP check, then licensed providers (Hunter included).
- **Mobile:** licensed providers only, never guessed. A provider template is included; no phone provider is wired up yet.
- **Credits:** an append-only ledger with hold, capture and release. The **owner account never pays**.
- **Safety:** suppression list, opt-out flow, daily caps, encrypted values, HMAC hashes, 12-month retention.

```
backend/    FastAPI app (app/), tests, .env.example
extension/  Manifest V3 extension (plain JS, no build step)
mock/       a LinkedIn-like profile page with synthetic data, for development
```

## 1. Run the backend

```bash
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
```

Fill in `.env`:

```bash
python -c "import secrets;print('cl_'+secrets.token_urlsafe(32))"                  # OWNER_API_KEY
python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"  # FERNET_KEY
python -c "import secrets;print(secrets.token_hex(32))"                             # HMAC_KEY
```

Then:

```bash
uvicorn app.main:app --reload --port 8000
pytest -q                      # 7 tests
```

Open http://localhost:8000/docs for the interactive API, and http://localhost:8000/mock/in/priya-sharma-demo for the mock profile.

## 2. Load the extension

1. Open `chrome://extensions`, turn on **Developer mode**, click **Load unpacked**, pick the `extension/` folder.
2. Open the extension's **Settings** (details page, then Extension options). Backend URL `http://localhost:8000`; API key = your `OWNER_API_KEY`.
3. Go to the mock profile page, click the toolbar icon to open the side panel, then **Look up this profile**, **Check availability**, **Unlock**.

The demo person returns a seeded email and mobile with no provider keys. For real lookups, add a `HUNTER_API_KEY`.
Then type the company domain in the panel, or let Hunter resolve it.

## 3. Owner vs. other users (billing)

| Who | How they get access | Pays credits? |
| --- | --- | --- |
| You (owner) | `OWNER_API_KEY` in `.env` | No: unlimited |
| Anyone else | You create them: `POST /v1/admin/users` with your key | Yes: 1 per email, 5 per mobile, only on a hit |

```bash
curl -X POST http://localhost:8000/v1/admin/users \
  -H "Authorization: Bearer $OWNER_API_KEY" -H "Content-Type: application/json" \
  -d '{"email":"friend@example.com","credits":25}'
# returns their api_key once; they paste it into the extension's Settings

curl -X POST http://localhost:8000/v1/admin/credits \
  -H "Authorization: Bearer $OWNER_API_KEY" -H "Content-Type: application/json" \
  -d '{"email":"friend@example.com","amount":100}'
```

Payments are not wired in. To sell credits, add a Razorpay or Stripe webhook that calls `credits.grant(...)`.

## 4. Put it on your GitHub

```bash
cd contactlens
git init && git add . && git commit -m "ContactLens study build"
git branch -M main
git remote add origin https://github.com/shaikmdarifcse23-byte/contactlens.git   # create the empty repo on github.com first
git push -u origin main
```

`.env` and `*.db` are git-ignored. Never commit keys.

## 5. Let others use it

1. **Host the backend** on any service that runs a Python web app (Render, Railway, Fly.io, a VPS). Set the same
   variables as `.env` in its dashboard. Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`.
   For more than a handful of users, move from SQLite to Postgres.
2. **Point the extension at it:** add `https://your-backend-host/*` to `host_permissions` in `extension/manifest.json`.
   Users enter that URL in Settings.
3. **Share the extension:** zip `extension/` and send it for "Load unpacked", or publish it on the Chrome Web Store.
   That needs a developer account, a privacy policy and a data-use disclosure.
4. **SMTP checks** need outbound port 25, which most home ISPs and many clouds block. Run the verifier on a host
   that allows it, with its own domain, reverse DNS and SPF, then set `SMTP_ENABLED=true`.

## 6. Before anyone else uses it

This handles personal data about people who never signed up. LinkedIn's User Agreement bars extensions that scrape
or overlay the site. India's DPDP Rules 2025 and the GDPR apply to storing and serving contact details, and
France's CNIL fined KASPR, an extension like this one, €240,000 in 2024. Keep it to synthetic and consented data
unless a lawyer has reviewed your setup.
