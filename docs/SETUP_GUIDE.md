# SlotGuard: Setup guide

This guide has two parts:

- **Part 1: what you do yourself.** Work in your browser and with your own accounts, in this order: **set everything up first** (GitHub, diagrams, live demo), **then check everything** on the live link (and on your Mac too, once Docker works), then (optionally) publish a release. Each step is written for a first-time user.
- **Part 2: what was already run for you.** Every terminal command (install, migrate, test, build, Docker, load test, screenshots), with the exact commands and the results from the last run, so you can re-run any of them.

> **No payments.** Everything here uses free plans: Docker Desktop (personal use), GitHub (public repo + Actions), and for the live demo Neon, Upstash and Render. None of them can bill you unless you add a card and upgrade. **If any website asks for a credit card, stop and skip that step.** The app itself never calls a paid or third-party API.

| Part | Step | Time | Required? |
|---|---|---|---|
| 1 | 1.1 Check Docker Desktop is running | 2 min | **optional, skip for now** |
| 1 | 1.2 Put the code on GitHub and turn on CI | 20 min | ✅ done |
| 1 | 1.3 Diagrams | — | ✅ done (8 diagrams in README and DESIGN.md) |
| 1 | 1.4 Make the GitHub page look finished | 5 min | yes |
| 1 | 1.5 Free live demo (Neon + Upstash + Render) | 40 min | yes (you chose to) |
| 1 | 1.6 Check everything with WHAT_TO_CHECK.md (live link, or localhost without Docker) | 40 min | yes |
| 1 | 1.7 Publish a release | 5 min | optional |
| 2 | 2.1–2.9 Commands that were run, with results | already done | re-run any time |

---

# Part 1: what you do

## 1.1 Check Docker Desktop is running (optional: skip it if Docker won't open)

**Short of time, or Docker won't open? Skip this step.** Nothing else in Part 1 needs Docker on your Mac:
- Render builds the Docker image on its own servers for the live demo (step 1.5).
- GitHub Actions builds it on every push (the **docker** job in CI). Your green CI run already proves the image builds.
- You can do all the app checks (step 1.6) on the live link instead of <http://localhost>.
- All the Docker results in Part 2 (step 2.6) were already run and passed.

Docker is only needed to run the full local stack (two API copies behind Nginx, plus Prometheus and Grafana dashboards). Come back to this when you have time.

<details>
<summary>If you want to try fixing Docker later</summary>

1. Quit Docker completely: click the whale in the menu bar → **Quit Docker Desktop**. If there's no whale, open **Activity Monitor**, search `Docker`, select each Docker process and click **✕ → Force Quit**.
2. Open **Applications → Docker** again and wait 1–2 minutes. The first start after a macOS update can be slow.
3. Still nothing? Restart the Mac and try once more.
4. Still nothing? Download the latest Docker Desktop for **Apple silicon** or **Intel** (Apple menu → **About This Mac** shows which) from <https://www.docker.com/products/docker-desktop/>, drag it into Applications and replace the old one. It's free for personal use; skip any sign-in prompt.

</details>

Once Docker opens:

1. Look at the top menu bar for the **whale icon**. If it's missing, open **Applications → Docker** and wait until the whale stops animating.
2. Open **Terminal** (`Cmd + Space`, type `Terminal`, press Enter) and paste:
   ```bash
   cd "/Users/shrustijain/Documents/Off Campus Placement/SlotGuard"
   docker compose ps
   ```
3. **You should see** eight lines (api-1, api-2, worker, postgres, redis, nginx, prometheus, grafana). The api, postgres and redis lines say `(healthy)`.
4. If nothing is listed, start the stack with `docker compose up -d`, which takes a few seconds.

If Terminal says `docker: command not found`, run this once, then retry:
```bash
echo 'export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"' >> ~/.zshrc && source ~/.zshrc
```

## 1.2 Put the code on GitHub and turn on CI ✅ (done)

### Create the repository (browser)
1. Go to <https://github.com> and sign in as **Sagnik120**.
2. Click the **+** icon (top right) → **New repository**.
3. **Repository name:** `SlotGuard` (exactly this; the README badge points at `Sagnik120/SlotGuard`).
4. **Description:** `Full-stack booking app on a contention-safe reservation engine: six concurrency strategies benchmarked on PostgreSQL 18`.
5. Choose **Public**. Leave **Add a README**, **.gitignore** and **license** unticked (the repo already has them).
6. Click **Create repository** and keep the page open.

### Push the code (Terminal; you run these, since git was never run for you)
Paste these lines one at a time:
```bash
cd "/Users/shrustijain/Documents/Off Campus Placement/SlotGuard"
git init -b main
git add .
git status --short | wc -l
```
The last command prints a number. **It should be roughly 200–260.** If it shows thousands, stop: something that should be ignored (such as `node_modules`) got in. Run `rm -rf .git`, check `.gitignore`, and start again from `git init`.

Then:
```bash
git status | grep -E "node_modules|\.venv|\.env$|static/dist" ; echo "nothing above this line = good"
git commit -m "SlotGuard v2.0.0: full-stack booking app on a contention-safe engine"
git remote add origin https://github.com/Sagnik120/SlotGuard.git
git push -u origin main
```
If Git asks for a password, it wants a **Personal Access Token**, not your GitHub password:
1. GitHub → your avatar (top right) → **Settings**.
2. Left menu, at the bottom: **Developer settings** → **Personal access tokens** → **Tokens (classic)** → **Generate new token (classic)**.
3. Note: `slotguard push`. Expiration: 30 days. Tick **repo** and **workflow** (needed to push the CI file). Click **Generate token**.
4. Copy the token and paste it when Git asks for the password. The paste is invisible; that's normal.

### Turn on CI
1. Refresh the repo page. Your files should be there.
2. Click the **Actions** tab. If you see a yellow box, click **I understand my workflows, go ahead and enable them**.
3. Open the running **ci** workflow. Four jobs should turn green: **lint**, **web** (typecheck + tests + build of the React app), **test** (178 tests against real PostgreSQL 18 and Redis) and **docker** (builds the image). This takes about 5–8 minutes.
4. Go back to the **Code** tab. The **ci** badge at the top of the README says **passing**.

If a job is red, click it, open the failing step and read the last 30 lines. GitHub Actions is free for public repositories.

## 1.3 Make 7 diagrams in Gemini and send them to me ✅ (done: 8 diagrams are now in README.md and DESIGN.md)

[DIAGRAM_PROMPTS.md](DIAGRAM_PROMPTS.md) starts with a **main set of 7 prompts**, chosen so that each diagram shows a different strength of the project. In README order, they tell the story an interviewer follows: the product → the bug → the engine → the trade-offs → the safety net → the hard edge cases → reliable events. The 5 "Extras" at the bottom are optional.

| # | Save as | Goes in the README under | What it shows off |
|---|---|---|---|
| 1 | `fullstack.png` | Architecture (top) | The whole product: React app, FastAPI, engine, PostgreSQL, Redis, workers, live-demo hosts |
| 2 | `race-before-after.png` | The bug is real without tricks | Why naive check-then-insert double-books, and how the exclusion constraint prevents it |
| 3 | `architecture.png` | Architecture | Inside the engine: Nginx, 2 API replicas, admission control, strategies, outbox, workers, Prometheus/Grafana |
| 4 | `strategies.png` | Benchmarks | Six concurrency strategies compared: mechanism, who waits, failure mode, measured cost |
| 5 | `defence-in-depth.png` | The app | Strategy switchable live by the admin; the database constraint as the final guard; race-lab proof |
| 6 | `hold-lifecycle.png` | Failure modes | Hold → confirm racing the expiry sweeper, made safe by row locks and SKIP LOCKED |
| 7 | `outbox.png` | What else is inside | Transactional outbox → Redis stream → idempotent consumer (no lost or duplicate notifications) |

**For each prompt (3–5 minutes each):**
1. Open <https://gemini.google.com> (the free chat; no API key, nothing to pay). Start a **new chat** for each diagram, so the previous one doesn't influence it.
2. Open [DIAGRAM_PROMPTS.md](DIAGRAM_PROMPTS.md), copy the prompt's text from inside its grey box, paste it into Gemini and send.
3. **Check every label against the prompt** (numbers, SQL words, error codes like `23P01`). If one is wrong, reply *"fix the label X to Y"*. A wrong label is worse than no diagram.
4. Download the image and save it in one folder, for example `~/Desktop/slotguard-diagrams/`, with the exact file name from the table.
5. If Gemini keeps garbling text, ask *"give me this diagram as Mermaid code"*, paste it into <https://mermaid.live>, and use **Actions → PNG** to download it.

**Then:** send me the folder path in the chat. I'll copy the images into `docs/images/`, put each one in its README section (plus DESIGN.md where it fits), and check that every link works. Then push the change yourself:
```bash
git add docs/images/*.png README.md DESIGN.md && git commit -m "docs: architecture and design diagrams" && git push
```

Out of time? Make them in table order and send whatever you have. The first 4 carry the most weight.

## 1.4 Make the GitHub page look finished
1. On the repo page, click the ⚙️ gear next to **About** (right side).
2. **Topics:** add `postgresql`, `concurrency`, `fastapi`, `react`, `typescript`, `redis`, `system-design`, `benchmarking`, `full-stack`. Click **Save changes**.
3. Pin it: open your GitHub profile → **Customize your pins** → tick **SlotGuard** → **Save pins**.
4. Scroll the README on GitHub and check that the app screenshots (`docs/images/app-*.png`, captured in Part 2, step 2.8) display. (Do this after step 1.3, once your diagrams are in.)

## 1.5 Free live demo (Neon + Upstash + Render, no credit card)
This gives you a public link such as `https://slotguard-xxxx.onrender.com`. Do it after the code is on GitHub (step 1.2), because Render builds from your repository.

It uses three free plans. None of them bills you unless you add a card and upgrade, which you should not do. Free-plan numbers change from time to time, so glance at each pricing page when you sign up.

| Service | Free-plan limits that matter | What happens at the limit |
|---|---|---|
| **Neon** (PostgreSQL) | 0.5 GB storage; compute sleeps after 5 min idle; a monthly compute-hour allowance | The database pauses until next month. No bill |
| **Upstash** (Redis) | A monthly command allowance (about 500,000 commands at the time of writing) and 256 MB | Upstash stops serving requests until the month resets. No bill |
| **Render Web Service** | 750 instance-hours a month; sleeps after 15 min without visitors | The service stops until next month. No bill |

### Read this first: what Upstash's monthly limit means for you

This is a **showcase demo** that someone opens once in a while, not a service people rely on. For that use, the free Upstash plan is fine. You also get to list Postgres (Neon), Redis (Upstash) and Render on your resume and in the README.

- **Usage:** while the service is awake, the background workers use about 29,000 Redis commands an hour. While it's asleep (after 15 minutes without visitors), they use nothing. One visit costs about 8,000–10,000 commands, so the free allowance covers roughly **50 visits a month**. A full 40-minute check (step 1.6) costs about 20,000.
- **If the limit is reached, the app keeps working. Visitors can still see and use everything:** the landing page and its live race, sign-in, browsing spaces, booking, the double-booking guarantee and all admin pages. They run on Postgres. SlotGuard notices Redis is gone and switches to its built-in **degraded mode**. A circuit breaker stops it waiting on Redis, so the pages stay fast.
- **Only these pause until the month resets:** availability caching (pages read straight from Postgres instead), rate limiting and the waiting room (requests are let through), and new notifications (each event stays in the Postgres outbox; if it gives up after 5 tries, an admin can replay it from **Admin → Event outbox** once Redis is back). The admin **Overview** shows *Redis: down: degraded mode*, which is itself a nice thing to show in an interview.
- **No charge, ever,** as long as you don't add a card and upgrade.
- Leave `SLOTGUARD_RUN_WORKERS_IN_API=true`. Setting it to `false` saves commands, but then expired holds are never released, so abandoned held slots would stay blocked.
- Never run k6 or other load tests against the live link.

### A. Neon (database)
1. Go to <https://neon.tech> → **Sign up** → **Continue with GitHub**. Do not add a payment method.
2. **Create project:** name `slotguard`. **Postgres version:** 18 if offered, otherwise 17 (everything works on 17; only the optional *PG18 temporal* strategy is hidden). **Region:** *AWS Asia Pacific (Singapore)*. Click **Create**.
3. On the project page click **Connect**. In the dialog, **turn OFF "Connection pooling"** and copy the connection string. It looks like
   `postgresql://neondb_owner:XXXX@ep-name-123.ap-southeast-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require`
4. Make two edits in a text editor:
   - change `postgresql://` to `postgresql+asyncpg://`
   - replace everything after `?` with `ssl=require`

   Result: `postgresql+asyncpg://neondb_owner:XXXX@ep-name-123.ap-southeast-1.aws.neon.tech/neondb?ssl=require`. This is your **DATABASE_URL**. Keep it private; it contains a password.

### B. Upstash (Redis)
1. Go to <https://upstash.com> → **Login / Sign up** → **Continue with GitHub** (or Google). Do not add a payment method.
2. In the console, click **Redis** → **+ Create Database**.
3. **Name:** `slotguard` · **Primary region:** *AWS ap-southeast-1 (Singapore)*, the same area as Neon and Render · leave **Eviction** off · **Plan:** **Free**. Click **Create**.
   If it asks you to choose a paid plan or enter a card, go back and choose **Free**.
4. On the database page, under **Connect**, choose the **Redis** / `redis-cli` tab (not *REST*). Copy the URL. It looks like
   `rediss://default:AbCdEf123...@apt-otter-12345.upstash.io:6379`
   Make sure it starts with **`rediss://`** (two s's means encrypted; Upstash requires it). This is your **REDIS_URL**. Keep it private; it contains a password.
5. Later, the **Usage** tab of this page shows how many commands you've used this month. Check it once a week or so.

### C. Render Web Service (the app)
1. Go to <https://render.com> → **Get Started for Free** → **GitHub**. Allow access to the `SlotGuard` repository. Do not add a payment method.
2. Dashboard → **+ New** → **Web Service** → choose the `SlotGuard` repo → **Connect**.
3. Fill in:
   - **Name:** `slotguard` · **Region:** *Singapore* (same region as Neon and Upstash) · **Branch:** `main`
   - **Language:** **Docker** (detected from the `Dockerfile`) · **Instance type:** **Free**
4. **Environment Variables** → **Add Environment Variable** for each row. For the two secrets, run `openssl rand -hex 32` in Terminal and paste the output:

   | Key | Value |
   |---|---|
   | `SLOTGUARD_DATABASE_URL` | your DATABASE_URL from A |
   | `SLOTGUARD_REDIS_URL` | your REDIS_URL from B |
   | `SLOTGUARD_ENV` | `prod` |
   | `SLOTGUARD_JWT_SECRET` | a random string from `openssl rand -hex 32` |
   | `SLOTGUARD_ADMISSION_SECRET` | another random string |
   | `SLOTGUARD_RUN_WORKERS_IN_API` | `true` |
   | `SLOTGUARD_SEED_DEMO_ON_STARTUP` | `true` |
   | `SLOTGUARD_ALLOW_USER_HEADER` | `false` |
   | `SLOTGUARD_DB_POOL_SIZE` | `5` |
   | `WEB_CONCURRENCY` | `1` |

5. **Advanced → Health Check Path:** `/healthz`.
6. Click **Create Web Service**. The first build takes 6–10 minutes (it builds the React app and the Python image). The log ends with lines containing `slotguard up` and `demo seed`.
7. Open the URL at the top of the page (ending in `.onrender.com`) and try the landing race, a demo sign-in and one booking. You can also run the automatic check against it:
   `.venv/bin/python scripts/smoke_e2e.py --base https://YOUR-URL.onrender.com`

**Good to know:**
- After 15 minutes without visitors the service sleeps, and the next visit takes 30–60 seconds to wake it. Open the link a minute before you share it.
- **Never run k6 or other load tests against the free services.** The numbers mean nothing, and a load test burns the free allowance.
- **Do not put the Neon or Upstash URLs in your local `.env` file.** They belong only in Render's Environment tab. Your local `.env` points at the Postgres and Redis on your Mac (`localhost`), and it should stay that way: the tests, benchmarks and `make seed` use it, and pointed at Neon they would fill the free database with millions of rows and use up the Upstash allowance in minutes. To keep the URLs safe, store them in a password manager or Apple Passwords. (`.env` is in `.gitignore`, so it is never pushed either way.)
- Then add the link to the README header (`**Live demo:** https://...`), to the GitHub **About → Website** field, and to your resume.


## 1.6 Check everything

Open **[WHAT_TO_CHECK.md](WHAT_TO_CHECK.md)**. It's a click-by-click tour of the landing page, sign-in, booking, the two-window double-booking test and every admin page, and it says what you should see at each step. You can check in either place:

| Where | Needs Docker? | What you can check | Best for |
|---|---|---|---|
| **Live link** (`https://YOUR-URL.onrender.com`) | no | Everything in sections 1–5 and 7 | **Recommended.** It's what recruiters will open, and checking it proves the deployment works |
| **Localhost without Docker** (`http://localhost:8000`) | no: it uses the Homebrew PostgreSQL 18 and Redis already installed on this Mac | Everything in sections 1–5 (see WHAT_TO_CHECK section 0, Option B) | Checking with no wake-up delay and no Upstash usage |
| Localhost with Docker (`http://localhost`) | yes | Also section 6: two API replicas behind Nginx, Prometheus and Grafana | Later, once Docker opens |

**Is the live link alone enough?** Yes. It runs the same code and the same Docker image, so if sections 1–5 and 7 pass there, SlotGuard works. The local-only parts (two replicas, Grafana dashboards, load tests) were already run and passed for you in Part 2 (steps 2.3–2.7).

If you check on the live link, open it a minute early: the first visit after a quiet spell takes 30–60 seconds while the free service wakes up.

Demo accounts (one-click buttons on the sign-in page):

| Account | Email | Password |
|---|---|---|
| Member | `demo@slotguard.dev` | `slotguard-demo` |
| Admin | `admin@slotguard.dev` | `slotguard-demo` |

## 1.7 Publish a release (optional)

**You don't need this.** The code is already on GitHub, and the README, CI and live demo are what people look at. A release is a named snapshot, a git tag plus notes, shown in the repo's right sidebar under **Releases**. It's useful when people download versions of a library or app. For a portfolio project, it only adds a small "this is a finished version" signal.

If you want it anyway (2 minutes), name it **v2.0.0** so it matches the top entry of `CHANGELOG.md`. A tag that disagrees with the changelog looks careless:
1. On GitHub: repo page → **Releases** (right sidebar) → **Create a new release**.
2. **Choose a tag** → type `v2.0.0` → **Create new tag: v2.0.0 on publish**.
3. **Release title:** `v2.0.0`.
4. **Description:** 3–4 lines from the README's **Highlights** section.
5. Click **Publish release**.

---

# Part 2: commands that were run for you (with results)

Everything below ran on this Mac on **25 Dec 2026**. You don't need to repeat it. Re-run any step after you change code. Every command starts from the project folder:
```bash
cd "/Users/shrustijain/Documents/Off Campus Placement/SlotGuard"
```

### Results at a glance

| Check | Command | Result |
|---|---|---|
| Lint + format | `make lint` | clean |
| Backend tests | `make test` | **178 passed** (60 unit · 92 integration · 23 concurrency · 3 property), **90 %** line coverage |
| Frontend | `make web-test` | `tsc` clean, **11 passed** |
| Frontend build | `make web` | built into `app/static/dist` |
| Docker stack | `docker compose up --build -d` | 8 services up; api ×2, postgres and redis healthy |
| End-to-end smoke (Docker, via Nginx) | `make smoke BASE=http://localhost` | **51 passed, 0 failed** |
| End-to-end smoke (single process) | `make smoke BASE=http://localhost:8000` | **51 passed, 0 failed** |
| Prometheus / Grafana | API checks | 2/2 targets **up**; Grafana healthy |
| k6 spike (50 users, 1 slot) | see 2.7 | naive and constraint: 1 created, 49 conflicts, 0 errors |
| Screenshots | see 2.8 | 11 images in `docs/images/app-*.png` |

### 2.1 Tools
Already installed: Python 3.12, Node 20, Homebrew PostgreSQL 18 and Redis, k6 and Docker Desktop. On a new Mac:
```bash
brew install python@3.12 node@20 postgresql@18 redis k6
brew install --cask docker
```

### 2.2 Python environment
```bash
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

### 2.3 Lint and backend tests
The tests need a PostgreSQL database called `slotguard_test` and a Redis. The easiest source is the Docker stack:
```bash
docker compose exec postgres createdb -U slotguard slotguard_test     # once; "already exists" is fine
export SLOTGUARD_TEST_DATABASE_URL=postgresql+asyncpg://slotguard:slotguard@localhost:5432/slotguard_test
export SLOTGUARD_TEST_REDIS_URL=redis://localhost:6379/15
make lint
make test        # 178 passed
make cov         # the same tests plus a coverage table: TOTAL 90 %
```
The integration, concurrency and property tests run against **real PostgreSQL 18 and Redis**, and the schema is built by the real Alembic migrations.

### 2.4 Frontend: typecheck, tests, build
```bash
make web-test    # tsc --noEmit + 11 Vitest tests
make web         # npm ci + vite build -> app/static/dist (FastAPI serves it)
```

### 2.5 Run without Docker (single process)
```bash
brew services start postgresql@18 redis
createuser -s slotguard; createdb -O slotguard slotguard        # once
export SLOTGUARD_DATABASE_URL=postgresql+asyncpg://slotguard@localhost:5432/slotguard
make migrate
SLOTGUARD_RUN_WORKERS_IN_API=true make run                      # http://localhost:8000
```
Ports 5432 and 6379 must be free, so stop the Docker stack first (`docker compose down`), or simply use Docker.

### 2.6 Docker stack
```bash
cp -n .env.example .env          # once
docker compose up --build -d     # rebuilds the image with the latest code; keeps the database
docker compose ps
```
The image build compiles the React app in a `node:20` stage and copies it into the Python image. At startup each API copy runs the migrations (under a Postgres advisory lock, so two copies don't clash) and seeds the demo accounts, spaces and bookings.

### 2.7 End-to-end smoke test and k6
```bash
make smoke BASE=http://localhost          # same as: .venv/bin/python scripts/smoke_e2e.py --base http://localhost
```
It covers health, the SPA routes, public stats, demo logins, roles, booking, the 409 on a double booking, idempotent replay, hold → confirm/release, reschedule, `.ics`, cancel, notification delivery, live strategy switch, maintenance mode, race lab in both arenas, conflict repair and every admin endpoint. It creates one throwaway member, cancels its own bookings and restores admin settings.

A small k6 spike: 50 virtual users fight over one slot. k6 signs in as the demo admin to create its test resources.
```bash
for s in naive constraint; do STRATEGY=$s BASE_URL=http://localhost VUS=50 SLOTS=1 k6 run -q bench/k6/spike.js; done
```
Result: `[naive] created=1 conflicts=49` and `[constraint] created=1 conflicts=49`, with 0 errors. Over HTTP on a laptop the naive race window rarely opens at this size. The in-process race lab and `make bench-spike` widen it deliberately (see README, "The bug is real without tricks"). On macOS, run `sudo sysctl -w kern.ipc.somaxconn=4096` before a 1,000-user k6 run.

### 2.8 Screenshots for the README
The images in `docs/images/app-*.png` were taken from the running app with a headless Chromium (Playwright, installed in a temporary folder, not in the project). To refresh one, take a new screenshot yourself (`Cmd + Shift + 4`) at about 1440 × 900 and keep the same file name.

### 2.9 Benchmarks (already in `bench/results/`)
The committed numbers were measured on this Mac (median of 3 runs). To reproduce them (about 15 minutes, all local and free):
```bash
export SLOTGUARD_DATABASE_URL=postgresql+asyncpg://slotguard:slotguard@localhost:5432/slotguard
make seed explain bench-spike bench-matrix
.venv/bin/python -m bench.summarize bench/results/spike.json bench/results/matrix.json
make audit       # full-table double-booking audit: bookings = 0
```
`make seed` adds 5M benchmark rows. They're marked *internal*, so they never appear in the app, and the admin audits stay fast because they scan member spaces plus the 200 most recent race resources. `make audit` is the full-table check.

### Fixes made during this verification
- The landing-page stats and the conflict center timed out after a 5M-row benchmark seed. The interactive audits are now scoped (see 2.9), and a test covers this.
- Benchmark resources created by older code showed up as bookable spaces and blocked demo seeding. Migration 0002 now marks them internal, and `POST /resources` always creates internal resources.
- The in-process notification consumer waited longer than the Redis socket timeout and logged an error every second. Fixed.
- Badge styling clashed with the logo class, which made the "active" badges huge. Fixed.

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| `docker: command not found` | See the PATH line in 1.1 |
| A port (80, 5432, 6379, 3000, 9090) is in use | Quit the other program (`brew services stop postgresql@18 redis`), or change the left-hand number in `docker-compose.yml`, e.g. `"8080:80"` |
| The app says "frontend not built" | `make web`, or `docker compose up --build -d` |
| Tests are all "skipped" | The test database isn't reachable. Check the two `SLOTGUARD_TEST_*` variables and that `slotguard_test` exists |
| `column ... already exists` in the api logs | Old image: `docker compose up --build -d` |
| Render log: `ssl`/`sslmode` error | The URL must end in `?ssl=require` (not `sslmode`) |
| Render log: `prepared statement ... does not exist` | You copied Neon's *pooled* URL. Copy it again with pooling OFF |
| Render: `/readyz` shows `"redis": false` | Check the Upstash URL starts with `rediss://` (two s) and is the Redis URL, not the REST URL. Also check the Upstash **Usage** tab: if the monthly allowance is used up, Redis stays off until next month. The app still works without Redis (degraded mode) and nothing is billed |
| GitHub push rejected: "refusing to allow ... workflow" | Your token needs the **workflow** scope (1.3) |
