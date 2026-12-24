# Frost — SmartFridge Vision

**A zero-waste kitchen app with an AI agent.** Snap a photo of your fridge — by **file
upload**, **phone/webcam** — and it returns a structured inventory with **per-item
freshness**, powered by a vision-language model. On top of that, **Chef** (a tool-using
AI agent) plans your meals, keeps a shopping list, warns you before food spoils, and only
changes your fridge after you confirm. Recipe matching runs on an **ingredient-embedding
model the project trains itself** (3-way ensemble, 78.6% cuisine accuracy in nested
cross-validation) and a trained **cuisine guesser** (79.2% exact / 93.3% top-3), over
1,285 recipes (39 hand-written + 1,246 imported, mostly Indian).

**Status: feature-complete (v1.0, December 2026).** See [Project status](#project-status)
for what's done and the ideas left for the future.

---

## What you get

The **Frost** UI works on laptop (frosted-glass sidebar) and phone (glass tab bar with a
big Scan button), with a manual light/dark toggle. Sections:

- **My Fridge** — your current inventory at a glance: freshness rings/breakdown, a
  "use these first" nudge, items grouped by category, "use by" tracking for perishables.
- **Scan** — upload or webcam capture → item cards with name, count, category, colour-coded
  **freshness** and confidence; anything unidentifiable goes to **"Needs your input"**.
  Also **barcode lookup** (Open Food Facts) and **receipt scan** (paste a bill → items).
- **Recipes** — "cook now" ideas ranked by what you have and what's expiring, plus
  **semantic search** ("something creamy and warm" finds Paneer Butter Masala) and
  "find similar". **Cook mode**: step-by-step with timers and ingredient substitutions;
  "I cooked this" lowers the inventory and can save leftovers.
- **Chef** — chat with the AI agent. It answers from your real fridge, remembers your
  diet/allergies, adds to the shopping list, posts proactive alerts ("milk is past its
  best"), and **proposes** fridge changes that you Confirm. Works offline (simpler
  rule-based answers) if the AI is unreachable.
- **Plan** — a waste- and cost-minimising meal plan (ILP optimiser with a greedy
  fallback), **Autopilot week** under a ₹ budget, and a nutrition dashboard.
- **Cart** — the shopping list, plus **smart restock** alerts based on how fast you use
  things.
- **Insights** — waste & spend analytics (waste rate, money wasted, weekly trend) and the
  full scan history.
- **Live updates** across open tabs (Socket.IO), a `/health` check, automatic tests on
  every push (GitHub Actions), and a Docker setup.

---

## Requirements

- Python 3.11+
- An API key for any **OpenAI-compatible vision** chat-completions endpoint. The
  defaults target [OpenRouter](https://openrouter.ai)'s free vision tier (`:free` models).

---

## Setup

All commands below are for **PowerShell on Windows** (this project's environment).
On macOS/Linux, activate the venv with `source .venv/bin/activate` instead.

### 1. Create and activate a virtual environment

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

> If PowerShell blocks the activation script, run
> `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` once for this session.

### 2. Install dependencies

```powershell
pip install -r requirements.txt
```

### 3. Add your API key

Copy the example config and open `.env` in an editor:

```powershell
Copy-Item .env.example .env
```

Then set `VISION_API_KEY` to your key. Create a free OpenRouter key at
<https://openrouter.ai/keys>. The `.env` file is git-ignored — **never commit it**.

```dotenv
VISION_API_KEY=your_key_here
VISION_BASE_URL=https://openrouter.ai/api/v1
VISION_MODEL=nvidia/nemotron-3.5-super-vl:free
```

> **Free-tier note:** OpenRouter's `:free` models have rate limits (and some require a
> small one-time credit top-up to raise the daily cap). If you hit a limit, the app
> shows a friendly "rate limited" message — wait a moment, or switch to another `:free`
> model (see below). Better yet, configure a few [fallbacks](#fallbacks) so the app
> automatically tries another model or key when one is rate limited.

### 4. Run

```powershell
flask run
```

Then open <http://127.0.0.1:5000>. (You can also run `python app.py`, which starts the
same server with debug reload enabled.)

Upload a produce photo or capture one from your webcam, press **Analyze image**, and
within a few seconds you'll see the inventory cards.

### Scanning stopped working?

The scan (and Chef, which borrows the same models) runs on **free** AI models. Free models
get retired or go paid-only every few weeks, so this *will* happen from time to time; it
isn't a bug in the app. Fix it in two minutes:

```powershell
python scripts/check_vision.py
```

It tests each model in your `.env`, marks dead ones **GONE** (or **BUSY** if just rate
limited), and lists the free vision models available today. Copy one of those into the
dead `VISION_MODEL*` line in `.env` and restart the app.

**On the deployed site (Vercel)** the app does *not* read your `.env` — it uses the
values saved in Vercel. Change the same `VISION_*` variables in the Vercel dashboard
(**Project → Settings → Environment Variables**), then **Redeploy** (env changes only
apply to new deployments).

To make this rare: keep `VISION_MODEL_2=openrouter/free` (OpenRouter's auto-router always
picks a free image model that is currently up) and keep **slot 4 on a different provider**
(e.g. Groq) so one company's outage or daily free limit can't take scanning down. For a
truly maintenance-free setup, add a few dollars of credit on OpenRouter and use a cheap
*paid* vision model (no `:free` suffix) — paid ids don't get pulled, and a scan costs a
fraction of a cent.

---

## Configuration & swapping providers

Everything is controlled by three environment variables in `.env` — no code changes
needed to switch providers:

| Variable          | What it is                                             |
| ----------------- | ------------------------------------------------------ |
| `VISION_API_KEY`  | Your provider API key.                                 |
| `VISION_BASE_URL` | The OpenAI-compatible base URL (ends in `/v1`).        |
| `VISION_MODEL`    | The vision model id to call.                           |

The `_2` / `_3` / `_4` suffixed versions of these configure fallbacks — see
[Fallbacks](#fallbacks) below.

Because the app speaks the OpenAI chat-completions format, you can point it at any
compatible **vision** provider:

- **OpenRouter (default)** — aggregates many providers; `:free` models cost nothing.
  `VISION_BASE_URL=https://openrouter.ai/api/v1`
  `VISION_MODEL=nvidia/nemotron-3.5-super-vl:free`
  Browse current free vision models at <https://openrouter.ai/models> (filter by
  **input: image** and **price: free**), or just run `python scripts/check_vision.py`.
  `openrouter/free` is an auto-router that picks any free image model that's up.

- **Groq**
  `VISION_BASE_URL=https://api.groq.com/openai/v1`
  `VISION_MODEL=qwen/qwen3.8-27b`

- **Google Gemini** (OpenAI-compatible endpoint)
  `VISION_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai`
  `VISION_MODEL=gemini-2.0-flash` *(or another current Gemini vision model)*

- **Any other OpenAI-compatible vision provider** — set the base URL and model id they
  document.

> ⚠️ **Model ids change over time — free ones rotate especially fast.** The default is a
> starting point, not a guarantee. Before relying on it, **verify the current vision
> model id from your provider's model list** (for OpenRouter, the models page above). The
> model you pick **must support image input** — text-only models will fail to read the
> photo.

---

## Fallbacks

Free vision tiers rate-limit aggressively and rotate model ids, so a single hard-coded
model is fragile. The app supports a **primary plus up to seven fallbacks**, tried in
order until one succeeds. If an attempt fails — rate limited (429), rejected key
(401/403), unreachable endpoint, or an unreadable/garbled response — the app quietly
moves on to the next fallback, and only surfaces an error if **every** attempt fails.
Each attempt (and which one finally succeeded) is logged **server-side only**.

Configure fallbacks with the `_2` … `_8` suffixes on any of the three variables:

| Slot        | Variables                                              |
| ----------- | ------------------------------------------------------ |
| Primary     | `VISION_API_KEY`  / `VISION_BASE_URL`  / `VISION_MODEL`  |
| Fallback 1  | `VISION_API_KEY_2` / `VISION_BASE_URL_2` / `VISION_MODEL_2` |
| Fallback 2  | `VISION_API_KEY_3` / `VISION_BASE_URL_3` / `VISION_MODEL_3` |
| Fallback 3  | `VISION_API_KEY_4` / `VISION_BASE_URL_4` / `VISION_MODEL_4` |
| …           | …                                                      |
| Fallback 7  | `VISION_API_KEY_8` / `VISION_BASE_URL_8` / `VISION_MODEL_8` |

**Anything you leave blank in a fallback is inherited from the slot before it.** A
fallback is ignored entirely unless you fill in at least one of its variables, and exact
duplicate attempts are skipped so no call is wasted.

- **Just try different models** (same key + provider) — set only the model lines:

  ```dotenv
  VISION_API_KEY=your_openrouter_key
  VISION_BASE_URL=https://openrouter.ai/api/v1
  VISION_MODEL=nvidia/nemotron-3.5-super-vl:free
  VISION_MODEL_2=openrouter/free
  VISION_MODEL_3=nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free
  ```

- **Fall back to a different key** (e.g. when one hits its daily cap) — set the key:

  ```dotenv
  VISION_API_KEY_2=your_second_openrouter_key
  ```

- **Fall back to a different provider entirely** — set all three for that slot:

  ```dotenv
  VISION_API_KEY_4=your_groq_key
  VISION_BASE_URL_4=https://api.groq.com/openai/v1
  VISION_MODEL_4=qwen/qwen3.8-27b
  ```

- **Recommended spread** — different companies, so one outage or used-up quota can't stop
  scanning (all have free keys; Chef uses the same list):

  | Slot | Provider | `VISION_BASE_URL_N` | Example `VISION_MODEL_N` |
  |------|----------|---------------------|--------------------------|
  | 1–3 | OpenRouter | `https://openrouter.ai/api/v1` | `nvidia/nemotron-3.5-super-vl:free`, `openrouter/free` |
  | 4 | Groq | `https://api.groq.com/openai/v1` | `qwen/qwen3.8-27b` |
  | 5 | Google Gemini | `https://generativelanguage.googleapis.com/v1beta/openai` | a current `gemini-…-flash` |
  | 6 | Mistral | `https://api.mistral.ai/v1` | `mistral-small-latest` |
  | 7 | GitHub Models | `https://models.github.ai/inference` | `openai/gpt-4.1-mini` |

> Want more than seven fallbacks? Bump `_MAX_ATTEMPTS` in `vision_service.py` and add the
> matching `_9`, `_10`, … variables.

---

## Project structure

```
capstone/
├── app.py               # Flask + Socket.IO web layer: routes, image guards, error mapping
├── vision_service.py    # Vision model calls + fallbacks + robust JSON parsing
├── storage.py           # SQLite/Turso persistence (scans, perishables, waste, memory, cart…)
├── recommender.py       # Recipe / use-soon / shopping ranking on the trained embeddings
├── vectorstore.py       # Semantic recipe search (hybrid vector + lexical)
├── agent.py             # Chef: tool-using ReAct agent (native tools or JSON-action fallback)
├── offline_agent.py     # Rule-based Chef used when no AI model is reachable
├── kitchen.py           # Carries out confirmed Chef actions on the fridge
├── watcher.py           # Proactive briefings (expiry alerts) after scans / on a timer
├── telegram_bot.py      # Telegram bot: briefings with Do/Skip buttons, chat, photo scans
├── vision_health.py     # Tests every scan model (used by the script + the weekly check)
├── preferences.py       # Diet / allergy / dislike memory → recipe filtering
├── optimizer.py         # Zero-waste meal planner (ILP via PuLP, greedy fallback)
├── budget.py            # ₹ price table for Autopilot week / cost estimates
├── restock.py           # Consumption rate → "running out" alerts
├── cookmode.py          # Step-by-step cook mode + ingredient substitutions
├── receipts.py          # Receipt text → grocery items
├── nutrition.py         # Open Food Facts nutrition + barcode lookup
├── analytics.py         # Waste & spend analytics
├── build_embeddings.py  # Small teaching trainer (the shipped model comes from training/)
├── training/            # OFFLINE training pipeline for the shipped embeddings (see its README)
├── scripts/
│   ├── check_vision.py  # "Is scanning working?" health check for the vision models
│   └── telegram_setup.py # One-time Telegram bot setup (chat id, connect, test)
├── data/                # recipes, ingredient aliases, trained embeddings (900-dim)
├── templates/ static/   # The Frost single-page UI
├── tests/               # pytest suite (300+ tests, run in CI)
├── docs/ROADMAP.md      # The original plan + what was built
├── Dockerfile, docker-compose.yml, vercel.json
├── .github/workflows/   # ci.yml (lint + tests), automation.yml (hourly / weekly checks)
├── requirements*.txt    # runtime / dev / ML / training deps
└── .env.example         # Config template (copy to .env)
```

**Design note:** every core module (`vision_service`, `storage`, `recommender`, `agent`,
`optimizer`, …) is **framework-agnostic** — none imports Flask. `app.py` is a thin web
layer on top, which keeps the core easy to test and reuse.

### How an analysis flows

1. The browser sends the image to `POST /analyze` — as multipart form data (upload) or
   a base64 JSON body (webcam).
2. `app.py` validates it (rejects missing images and anything over 5 MB), downscales
   images whose longest side exceeds ~1600 px, and re-encodes to JPEG.
3. `vision_service.analyze_image` base64-encodes the image into a `data:` URL, then tries
   the configured provider attempts in order — the primary first, then each
   [fallback](#fallbacks) — until one returns a usable response. For each attempt it calls
   the vision endpoint and parses the response, stripping any ```` ```json ```` fences and
   normalizing the shape.
4. The parsed inventory JSON comes back to the page and renders as cards.
5. The scan is recorded to the local [history database](#inventory-history) with a
   UTC timestamp (best-effort — if the database is unavailable the analysis still
   returns normally). The newest scan is what the [My Fridge](#whats-in-my-fridge-now)
   view reads back as your current inventory.

Errors (missing/oversized image, network/API failure, HTTP 429 rate limits, and
unparseable model output) are turned into clean, friendly messages. Raw model text and
provider details are logged **server-side only** — never shown to the user.

---

## What's in my fridge now

The **My Fridge** section (the home view) answers the everyday question — *what's in my
fridge right now?* — without you scrolling through history. Because each scan captures
the whole fridge at one moment, the **most recent scan is treated as the current
inventory**. The view shows:

- an **"as of" timestamp** (in your local time) and whether it came from an upload or the
  webcam;
- a **total item count** and a **freshness breakdown** (how many fresh / ripe / use soon /
  spoiled / unknown);
- a **"use these first" callout** whenever something is spoiled or about to go;
- your items **grouped by category** (fruit, vegetable, dairy, …), each as a full card —
  with a **"Show all items"** toggle to collapse the list down to just the summary and
  callout when you only want the glance.

If you haven't scanned anything yet, it shows an empty state with a shortcut to the
Scan section. It's served by `GET /api/current`, which returns the current inventory (or
`{"scan": null}` when history is empty).

> The view starts from your last scan and then **subtracts what you've cooked since**
> (`storage.get_current_inventory()`), so it shows what's actually left. A new scan
> resets the baseline.

---

## Inventory history

Every successful scan is saved to a local **SQLite** database, so you build up a
timestamped record of what was in your fridge and **when**. Open **Insights → History** in
the UI to see past scans newest-first — each entry shows the date/time (in your local
timezone), whether it came from an upload or the webcam, and a quick row of the items
found with their freshness. Hit **"Show all items"** on any entry to expand a full
breakdown of *everything detected in that particular image* — grouped by category
(vegetables, fruit, dairy, …) as full cards, with anything the model couldn't identify
listed under "Needs your input". It's read from `GET /api/history` (metadata only — no
photos are stored).

Storage uses **libSQL** (a SQLite fork) through the `libsql-client` package, so the same
code runs against either a local file in development or a hosted **Turso** database in the
cloud. It's created automatically on first run. Which target is used is decided from the
environment at call time:

| Variable             | Default          | What it is                                                        |
| -------------------- | ---------------- | ----------------------------------------------------------------- |
| `DATABASE_PATH`      | `smartfridge.db` | Local SQLite file for history — used when no Turso URL is set.     |
| `TURSO_DATABASE_URL` | *(unset)*        | If set, connect to this Turso/libSQL database instead of the file. |
| `TURSO_AUTH_TOKEN`   | *(unset)*        | Auth token for the Turso database above.                          |

Locally you don't need Turso at all — leave the Turso vars unset and history is written to
the `DATABASE_PATH` file. The file (`*.db`) is git-ignored — it's your data, not code.
Delete it to clear all history; the app recreates an empty one on the next run. History is
best-effort by design: if the database can't be opened or written, it's logged server-side
and the core analysis keeps working — nothing about scanning depends on it.

Persistence lives in `storage.py`, which — like `vision_service.py` — has **no Flask
dependency**, so a future agent layer can read and write history directly.

---

## Suggestions & the recommender

The **Recipes** section answers the next everyday question after *"what's in my
fridge?"* — namely *"so what do I cook, and what should I use before it goes off?"* It
takes your current inventory (the latest scan) plus any **"use by" dates** you've
entered and produces three things:

- **Use soon** — items that are spoiled, past their use-by date, or due within a few
  days, most-pressing first, so nothing is quietly wasted.
- **Cook now** — recipes ranked by how much of each you already have and by whether they
  use up something expiring, so a suggestion is both convenient *and* waste-reducing.
- **Worth buying** — the few missing ingredients that would unlock the most
  near-complete recipes.

### The "use by" tracker

Reliable expiry data can't be read off a fridge photo, so instead of guessing (or doing
fragile OCR) the app lets you **enter a use-by date** per perishable — paneer, milk,
etc. — right in the app. Those dates drive the "use soon" list and push
recipes that consume the expiring item to the top. Tracked items are stored in a
`perishables` table and managed through small endpoints:

| Endpoint                          | What it does                                  |
| --------------------------------- | --------------------------------------------- |
| `GET /api/perishables`            | List tracked items, soonest use-by first.     |
| `POST /api/perishables`           | Add one (`{name, use_by}`, `use_by` = `YYYY-MM-DD`). |
| `DELETE /api/perishables/<id>`    | Stop tracking one item.                       |
| `DELETE /api/perishables`         | Clear all tracked items.                      |

### The recommender — the "built by us" ML piece

This is the component the project builds itself, in [`recommender.py`](recommender.py).
Matching *"what's in the fridge"* to *"what I can cook"* is more than string equality:
`curd` and `yogurt` are the same thing, and a fridge of `onion` + `tomato` + `ginger`
is *semantically* close to a curry even before an exact match. To capture that, each
ingredient is represented by a learned **embedding** — a dense vector. The shipped model
is a **3-way ensemble** (word2vec ⊕ FastText ⊕ PPMI-SVD, 900 dimensions, 2,511
ingredients incl. separate dals, hing, ajwain, jaggery) trained on ~2.5 million public
recipes (RecipeNLG + Food.com + What's Cooking). It scores **78.6%** on 20-cuisine
classification (5-fold nested CV, probe regularisation chosen inside each fold; 76.8%
with the earlier fixed probe settings, up from 76.67%), and an input-cleaning layer means **0%** of
ingredient names go unrecognised. The full training pipeline and results are in
[`training/README.md`](training/README.md). A recipe's final rank blends three signals:

- **coverage** (how much of the recipe you already have) — weighted highest,
- **expiry urgency** (does it use something that's expiring), and
- **embedding cosine similarity** between your fridge and the recipe.

If the trained vectors are ever missing, the recommender **degrades gracefully** to a
purely lexical (coverage + urgency) ranking — the app never breaks.

**How the ML stays lightweight.** The embeddings are trained **offline** (the
`training/` pipeline — see [`training/README.md`](training/README.md) for how to
retrain) and saved as plain JSON vectors in `data/ingredient_embeddings.json`. At
**runtime** the recommender reads that JSON and does the cosine math in **pure Python** —
no `numpy`, no model download — so `requirements.txt` stays tiny and the app runs
happily on Vercel. The training-only libraries live in separate requirements files.
(`build_embeddings.py` is a small teaching version of the trainer; it is not what
produced the shipped vectors.)

The bundled data files in `data/` are:

| File                         | What it is                                                   |
| ---------------------------- | ----------------------------------------------------------- |
| `recipes.json`               | The recipe corpus (id, title, canonical ingredients, tags). |
| `ingredient_aliases.json`    | Synonym → canonical map (curd → yogurt, capsicum, dal → lentil…). |
| `ingredient_embeddings.json` | The trained ingredient vectors (900-dim ensemble).          |

You can point the recommender at data files elsewhere with the optional `RECIPES_PATH`,
`INGREDIENT_ALIASES_PATH`, and `INGREDIENT_EMBEDDINGS_PATH` env vars (see
[`.env.example`](.env.example)); the defaults use the bundled copies.

The web layer exposes it at `GET /api/recommendations`, which reads the latest scan and
your tracked perishables, calls `recommender.recommend(...)`, and returns the use-soon /
recipes / shopping payload the Recipes section renders. Like the other core modules,
`recommender.py` has **no Flask dependency**, so an autonomous agent can call
`recommend()` directly.

---

## Deploy for free (Vercel + Turso)

The app runs on **Vercel's** free tier, with history stored in a free **Turso** database.
Turso is needed because a serverless platform's filesystem is ephemeral — a plain SQLite
file would be wiped between requests, so history wouldn't persist. Turso is a hosted,
SQLite-compatible database that solves exactly that. Config for the deploy lives in
[`vercel.json`](vercel.json); `app.py` is used directly as the serverless entry point.

1. **Create a Turso database** at [turso.tech](https://turso.tech) (sign in with GitHub).
   Create a database, then copy two values from its dashboard: the **database URL**
   (looks like `libsql://<name>-<you>.turso.io`) and a freshly-generated **auth token**.
2. **Import the repo into Vercel** at [vercel.com/new](https://vercel.com/new) — pick this
   GitHub repo. Vercel auto-detects the Python config; you don't need to change build
   settings.
3. **Add environment variables** in Vercel (Project → Settings → Environment Variables),
   matching your `.env`:
   - `TURSO_DATABASE_URL` and `TURSO_AUTH_TOKEN` — from step 1.
   - `VISION_API_KEY` — your vision provider key.
   - `VISION_BASE_URL` and `VISION_MODEL` — and any `*_2` / `*_3` / `*_4` fallbacks you use.
4. **Deploy.** Vercel builds and gives you a public URL. History and My Fridge now persist
   in Turso across restarts and redeploys.

> The Turso auth token is a secret — set it only in Vercel's dashboard (and your local
> `.env`), never in committed files.

---

## Automatic checks (it runs by itself)

On a normal server the watcher re-checks the fridge every hour by itself. On Vercel nothing
runs between visits, so a free **GitHub Actions schedule**
([`.github/workflows/automation.yml`](.github/workflows/automation.yml)) calls the live site:

| When | Calls | What happens |
|------|-------|--------------|
| Every hour, 07:30–21:30 IST | `POST /api/cron/watch` | The watcher looks at the fridge. If something changed (e.g. milk now expires tomorrow) a new briefing is filed — and sent to Telegram. |
| Mondays 09:00 IST | `POST /api/cron/vision-health` | Every scan model is tested. If one died, the run fails (GitHub emails you) and Telegram gets an alert naming free replacements. |

Both endpoints need `Authorization: Bearer <CRON_SECRET>`. To switch them on:

1. Make up a long random value: `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
2. Add it as `CRON_SECRET` in **Vercel** (Settings → Environment Variables) and **Redeploy**.
3. Add the same value as a **GitHub repository secret** named `CRON_SECRET`
   (repo → Settings → Secrets and variables → Actions → New repository secret).
4. Try it: repo → **Actions → Frost automation → Run workflow**.

(Vercel's own Cron also works — it sends the same `Bearer CRON_SECRET` header — but the free
plan only allows one run a day, hence GitHub.)

## Telegram bot

Frost on your phone, no app install: briefings arrive as messages with **✅ Do / ✖ Skip**
buttons, you can chat with Chef, and you can **send a fridge photo to scan it**. Commands:
`/brief`, `/fridge`, `/shopping`, `/help`. Only your own chat (`TELEGRAM_CHAT_ID`) is served;
anything that changes the fridge still waits for your ✅. The code is in
[`telegram_bot.py`](telegram_bot.py) (framework-agnostic) and `POST /api/telegram/webhook`.

Setup (once):

1. In Telegram, open **@BotFather** → `/newbot` → pick a name → copy the **token**.
2. Add `TELEGRAM_BOT_TOKEN=<token>` to your `.env`, then send your new bot "hi".
3. Run `python scripts/telegram_setup.py` — it prints your `TELEGRAM_CHAT_ID`. Add it to `.env`.
4. Add **both** `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` in Vercel, then **Redeploy**.
5. Run `python scripts/telegram_setup.py --connect https://<your-site>.vercel.app`, then
   `python scripts/telegram_setup.py --test`.

If the bot goes quiet, `python scripts/telegram_setup.py --status` shows Telegram's last error.
`GET /health` also reports `"telegram": "ready"` and `"scheduled_checks": true` once set up.

---

## Project status

**Feature-complete for the capstone (v1.0, December 2026).** Built: scanning with
freshness, live inventory + history, the trained recommender + semantic search, the Chef
agent (memory, shopping list, confirm-before-change, proactive alerts, offline mode),
meal planning with a budget, cook mode, receipt scan, restock alerts, nutrition, barcode
lookup, waste & spend analytics, live updates, the Frost UI, tests + CI, and Docker.
Since v1.0: **automatic hourly fridge checks + weekly scan-model checks** on the live site,
and the **Telegram bot** (alerts with Do/Skip buttons, chat with Chef, photo scans).

**Not built (future scope):**

- **User accounts & shared households** — login, and several people sharing one fridge.
- **Background jobs** (RQ + Redis) — run slow scans/plans in a worker.
- **Meal-plan calendar** — a week/month view on top of the existing planner.
- **Indian-first upgrade** — a bigger Indian ingredient vocabulary and recipe set, so the
  recommender is strongest on Indian home cooking.
- **Supervised cuisine classifier** — a prototype reached 80.5% top-1 / ~94% top-3; not
  shipped in the app.
