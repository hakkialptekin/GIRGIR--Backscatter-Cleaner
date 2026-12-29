# Gırgır — Community Collector Worker (Training Data + Google Sheets + Phone Alerts)

A single free Cloudflare Worker handling **both** (with built-in free-tier billing protection: **8 GB** total bucket ceiling, **10 MB** per-bundle limit, **60 uploads/day**, and **25 feedback alerts/day**):
1. **`POST /upload`** — Opt-in EXIF-scrubbed `(before.jpg, mask.png, after.jpg, meta.json)` training donations saved into your private Cloudflare R2 bucket (`quarantine/`).
2. **`POST /feedback`** — In-app **Geri Bildirim (Feedback)** messages (+ optional scrubbed photo/mask!) that:
   - Archive in private R2 (`feedback/`)
   - Automatically append a clean row to your **Google Sheet** (for easy sorting & status tracking)
   - Optionally send an **instant phone ping** via Telegram or Discord!

---

## Option A: Full Combined Setup (Cloudflare Worker + R2 + Google Sheet + Phone Ping)

1. Log in to Cloudflare & create your private R2 bucket (10 GB free, \$0 egress):
   ```bash
   npx wrangler login
   npx wrangler r2 bucket create girgir-training-data
   ```
2. Deploy the worker:
   ```bash
   cd collector-worker
   npx wrangler deploy
   ```
3. **Connect your Google Sheet (2 min):**
   - Create a new Google Sheet → **Extensions → Apps Script** → paste [`google_sheets_webhook.gs`](google_sheets_webhook.gs) → **Deploy → New deployment → Web app** (*Execute as: Me*, *Who has access: Anyone*).
   - Copy the Web App URL and save it as a secret in Cloudflare:
     ```bash
     npx wrangler secret put GOOGLE_SHEETS_WEBHOOK_URL
     ```
4. **(Optional) Instant Phone Pings:**
   - **Discord:** `npx wrangler secret put DISCORD_WEBHOOK_URL`
   - **Telegram:** `npx wrangler secret put TELEGRAM_BOT_TOKEN` and `npx wrangler secret put TELEGRAM_CHAT_ID`
5. **Connect your GitHub Releases (`Girgir-Setup.exe`):**
   In your GitHub Repo → **Settings → Secrets and variables → Actions → Variables**, add:
   - `BACKSCATTER_DONATE_URL` = `https://girgir-collector.<your-subdomain>.workers.dev/upload`
   *(Feedback automatically uses `/feedback` on the same Worker!)*

---

## Option B: Google Sheet Only (2-Minute Zero-Cloudflare Setup)
If you want in-app feedback logging to a Google Sheet *before* setting up Cloudflare:
1. Deploy [`google_sheets_webhook.gs`](google_sheets_webhook.gs) on your Google Sheet (step 3 above).
2. Set `BACKSCATTER_FEEDBACK_URL` in GitHub Repo Actions Variables (or your environment) to your Google Apps Script Web App URL. Every in-app feedback message lands directly in your Google Sheet!
