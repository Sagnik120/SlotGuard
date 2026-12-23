# SlotGuard: Setup guide (step by step, first-time friendly)

This guide covers everything that needs a browser, an account or your own machine. The code, tests, benchmarks and docs are already done. Work through the parts in order; each part says how long it takes and how to check it worked.

| Part | What | Time | Needed for |
|---|---|---|---|
| A | Install the tools on your Mac | 15 min | everything |
| B | Run the full stack locally with Docker | 10 min | screenshots, GIF, Grafana |
| C | Put the code on GitHub + turn on CI | 15 min | CI badge, recruiters |
| D | *(Optional, later)* Deploy a free live demo (Neon + Upstash + Render) | 40 min | a public link |
| E | Capture the README visuals (GIF, screenshots, diagrams) | 30 min | README polish |
| F | *(Optional, later)* Run the benchmarks on a fixed cloud VM | 60 min | cloud-VM numbers |
| G | Tag a release | 5 min | GitHub checklist |

> **Note on what already ran:** the tests and benchmarks were run on your Mac against a *temporary* PostgreSQL 18 and Redis (Homebrew binaries, with data in a temp folder). That temporary data may disappear after a reboot. Docker (Part B) is the permanent, reproducible way to run everything.

---

## Part A: Install the tools (one time)

### A1. Homebrew (probably already installed)
1. Open **Terminal** (press `Cmd + Space`, type `Terminal`, press Enter).
2. Run `brew --version`. If it prints a version, skip to A2.
3. Otherwise go to <https://brew.sh>, copy the one-line install command shown on the page, paste it into Terminal, press Enter and follow the prompts.

### A2. Docker Desktop
1. Go to <https://www.docker.com/products/docker-desktop/>.
2. Click **Download for Mac – Apple Silicon** (your Mac has an Apple M-series chip).
3. Open the downloaded `Docker.dmg` and drag the **Docker** whale icon into **Applications**.
4. Open **Applications → Docker**. Accept the terms. On the "Sign in" screen you can click **Skip** (no account needed).
5. Wait until the whale icon in the top menu bar stops animating.
6. Check: in Terminal run `docker compose version`. It should print a version.
7. Optional but recommended: open the Docker whale menu → **Settings → Resources** and give Docker at least **4 CPUs and 6 GB memory** → **Apply & restart**.

### A3. Python 3.12, k6, PostgreSQL client
```bash
brew install python@3.12 k6 libpq
brew link --force libpq        # gives you the `psql` command
```

### A4. Python environment for the repo
```bash
cd "/Users/shrustijain/Documents/Off Campus Placement/SlotGuard"
python3.12 -m venv .venv            # skip if the .venv folder already exists
.venv/bin/pip install -e ".[dev]"
```

---

## Part B: Run everything locally with Docker

```bash
cd "/Users/shrustijain/Documents/Off Campus Placement/SlotGuard"
cp .env.example .env                 # defaults are fine for local use
docker compose up --build -d         # the first build takes ~3-5 minutes
docker compose ps                    # every service should say "running" / "healthy"
```

Open these in your browser:

| URL | What you should see |
|---|---|
| <http://localhost> | the **SlotGuard race lab** page. Click **Race every strategy**: `naive` shows red double-bookings, every other row shows green `0 ✓` |
| <http://localhost/docs> | Swagger UI with all endpoints |
| <http://localhost:3000> | Grafana. Left menu → **Dashboards** → folder **SlotGuard** → **SlotGuard** (log in with `admin` / `admin` if asked, then click **Skip**) |
| <http://localhost:9090/targets> | Prometheus: two `slotguard-api` targets, both **UP** |

Run the test suite against the Docker database (in a second Terminal tab):
```bash
docker compose exec postgres createdb -U slotguard slotguard_test
export SLOTGUARD_TEST_DATABASE_URL=postgresql+asyncpg://slotguard:slotguard@localhost:5432/slotguard_test
export SLOTGUARD_TEST_REDIS_URL=redis://localhost:6379/15
make test            # expect: 120 passed
```

Seed 5M rows and run the benchmarks locally (optional, about 15 minutes):
```bash
export SLOTGUARD_DATABASE_URL=postgresql+asyncpg://slotguard:slotguard@localhost:5432/slotguard
make seed explain bench-spike bench-matrix
python -m bench.summarize bench/results/spike.json bench/results/matrix.json
```

> **k6 on macOS:** macOS only queues 128 pending TCP connections by default, so a 1,000-VU spike from a Mac shows `connection reset by peer`. Before running k6 locally, run `sudo sysctl -w kern.ipc.somaxconn=4096` (this resets on reboot), or run k6 from the Linux VM in Part F.

Stop everything with `docker compose down`, or `docker compose down -v` to also delete the database volume.

---

## Part C: Put the code on GitHub and turn on CI

### C1. Create the repository (browser)
1. Go to <https://github.com> and sign in.
2. Top-right **+** icon → **New repository**.
3. **Repository name:** `SlotGuard`. **Description:** `Contention-safe reservation engine. Six concurrency-control strategies benchmarked on PostgreSQL 18`.
4. Choose **Public**. Do **not** tick "Add a README", ".gitignore" or "license" (the repo already has them).
5. Click **Create repository**. Keep the page open; it shows your repo URL.

### C2. Push the code (Terminal)
Run:
```bash
cd "/Users/shrustijain/Documents/Off Campus Placement/SlotGuard"
git init -b main
git add .
git status                      # check: NO .env file and NO .venv folder in the list
git commit -m "SlotGuard v1.0.0: contention-safe reservation engine"
git remote add origin https://github.com/Sagnik120/SlotGuard.git
git push -u origin main
```
If Git asks for a password, use a **Personal Access Token**: GitHub → your avatar → **Settings → Developer settings → Personal access tokens → Tokens (classic) → Generate new token**, tick **repo**, generate, copy, and paste it as the password.

> A clean commit history matters (Playbook §4). For later changes, make small commits with clear messages, e.g. `bench: add 2,000-VU backpressure run`.

### C3. Badge links
The README badge already points at `Sagnik120/SlotGuard`. Name the GitHub repo exactly `SlotGuard` so the badge resolves; it shows "passing" after the first CI run.

### C4. Check CI
1. On the repo page click the **Actions** tab. If asked, click **I understand my workflows, go ahead and enable them**.
2. Open the **ci** run. Three jobs should go green: **lint → test → docker**. The test job runs all four suites against real Postgres 18 + Redis containers.
3. The badge at the top of the README turns green once the run passes.

### C5. Make the repo look finished
On the repo page, click the ⚙️ gear next to **About** (right side):
- **Topics:** `postgresql`, `concurrency`, `fastapi`, `redis`, `system-design`, `benchmarking`, `distributed-systems`, `python`.
- Save. Then pin the repo: your GitHub profile → **Customize your pins** → tick `SlotGuard`.

---

## Part D: Free live demo (Neon Postgres + Upstash Redis + Render), optional, for later

> Skipped for v1.0. When you do it, add a **Live demo** link to the README header and the GitHub **About → Website** field. Until then, the README advertises the one-command Docker run instead, so nothing looks unfinished.

The demo runs the API and workers in **one** free Render web service (`SLOTGUARD_RUN_WORKERS_IN_API=true`).

### D1. Neon (managed PostgreSQL)
1. Go to <https://neon.tech> → **Sign up** (GitHub login is quickest).
2. **Create project**: name `slotguard`, **Postgres version: 18** if offered (otherwise 17: everything works except the `temporal_pk` strategy, which the app detects and hides automatically), region closest to you (e.g. *AWS Asia Pacific (Singapore)*).
3. On the project dashboard click **Connect**. In the dialog:
   - **Turn OFF "Connection pooling"**. You need the *direct* connection: asyncpg's prepared statements and the per-session `statement_timeout`/`lock_timeout` settings don't work through a transaction-mode pooler.
   - Copy the connection string. It looks like `postgresql://neondb_owner:XXXX@ep-cool-name-123456.ap-southeast-1.aws.neon.tech/neondb?sslmode=require`.
4. Rewrite it for SlotGuard (two edits):
   - `postgresql://` → `postgresql+asyncpg://`
   - `?sslmode=require` → `?ssl=require` (and delete any `&channel_binding=...` part)

   Result: `postgresql+asyncpg://neondb_owner:XXXX@ep-cool-name-123456.ap-southeast-1.aws.neon.tech/neondb?ssl=require`. Save it in a notes file; this is your **DATABASE_URL**.

### D2. Upstash (managed Redis)
1. Go to <https://upstash.com> → **Sign up**.
2. **Redis → Create Database**: name `slotguard`, type **Regional**, same region as Neon, plan **Free**. Click **Create**.
3. On the database page, find the **Connect** section, choose the **redis-cli / URL** tab, and copy the URL that starts with `rediss://default:...@...upstash.io:6379`. This is your **REDIS_URL** (keep the double `s`: it means TLS).

### D3. Render (runs the Docker image)
1. Go to <https://render.com> → **Get Started** → sign up **with GitHub**, and allow access to the `slotguard` repo.
2. Dashboard → **+ New** → **Web Service** → pick the `slotguard` repo → **Connect**.
3. Fill in:
   - **Name:** `slotguard` (your URL becomes `https://slotguard-xxxx.onrender.com`)
   - **Region:** the closest to your Neon region
   - **Branch:** `main` · **Runtime / Language:** **Docker** (auto-detected from the `Dockerfile`)
   - **Instance type:** **Free**
4. Scroll to **Environment Variables** → **Add Environment Variable** for each row:

   | Key | Value |
   |---|---|
   | `SLOTGUARD_DATABASE_URL` | your DATABASE_URL from D1 |
   | `SLOTGUARD_REDIS_URL` | your REDIS_URL from D2 |
   | `SLOTGUARD_RUN_WORKERS_IN_API` | `true` |
   | `SLOTGUARD_DB_POOL_SIZE` | `10` |
   | `SLOTGUARD_ADMISSION_SECRET` | any long random string (e.g. run `openssl rand -hex 32` in Terminal) |
   | `WEB_CONCURRENCY` | `1` |

5. Open **Advanced** → **Health Check Path** → `/healthz`.
6. Click **Create Web Service**. The first deploy takes ~5 minutes. The logs should end with JSON lines like `"msg": "slotguard up: strategies=[...]"`. The container runs `alembic upgrade head` automatically before starting.
7. Open your service URL (shown at the top of the Render page, ending in `.onrender.com`) and click **Race every strategy**. Also open `/docs` and `/readyz` (expect `"db": true, "redis": true`).

> **Free-tier behaviour:** Render puts free services to sleep after ~15 minutes idle, and the first request then takes ~30-50 s to wake it. Before sharing the link (or an interview), open it once to warm it up. Do **not** run benchmarks against the free tier; its numbers are meaningless (use Part F).

### D4. Put the link everywhere
- README: add `**Live demo:** <your Render URL>` above the "Run it in one command" line.
- GitHub **About → Website** (Part C5).
- Your resume project line.

---

## Part E: README visuals

### E1. Demo GIF (the "hook" from the spec)
1. Install **Kap** (free GIF recorder): `brew install --cask kap`, or download from <https://getkap.co>.
2. Open <http://localhost> (Docker stack from Part B) and set **Contenders = 25**.
3. Start Kap, draw a frame around the browser content, click record, click **Race every strategy**, wait until all rows are filled, stop.
4. Export as **GIF**, ≤ 15 s, width ≤ 900 px. Save it as `docs/images/race-lab.gif`.
5. In README.md, add under "The bug is real without tricks": `![race lab](docs/images/race-lab.gif)`.

### E2. Audit-query screenshot (before → after)
```bash
# terminal 1: Docker stack from Part B is running
for s in naive constraint; do STRATEGY=$s BASE_URL=http://localhost VUS=300 SLOTS=1 k6 run -q bench/k6/spike.js; done
psql postgresql://slotguard:slotguard@localhost:5432/slotguard -f bench/audit.sql
```
Screenshot the terminal (`Cmd + Shift + 4`, then drag): `bookings_lab` > 0 (naive), `bookings` = 0 (constraint). Save as `docs/images/audit.png`.

### E3. Grafana screenshot
While a k6 matrix run is going (`HOT=1 STRATEGY=optimistic BASE_URL=http://localhost k6 run bench/k6/matrix.js`), open the Grafana dashboard, set the time range (top right) to **Last 5 minutes**, and screenshot the panels "Booking attempts", "p95/p99 by strategy" and "Strategy retries". Save as `docs/images/grafana.png` and add it to the README's Benchmarks section.

### E4. Diagrams
The README and DESIGN.md already contain Mermaid diagrams, which GitHub renders automatically. For polished images, use the prompts in [DIAGRAM_PROMPTS.md](DIAGRAM_PROMPTS.md) with Gemini, save the PNGs in `docs/images/`, and reference them in the README (e.g. replace the Mermaid architecture block with `![architecture](docs/images/architecture.png)`, keeping the Mermaid version in DESIGN.md).

---

## Part F: Benchmarks on a fixed cloud VM (optional, for later)

Laptop numbers are fine for development, but resume numbers should come from a machine anyone could rent. Example: a **DigitalOcean** droplet (AWS EC2 `c7g.xlarge` works the same way).

1. Go to <https://www.digitalocean.com> → sign up (new accounts usually get free credit).
2. **Create → Droplets**: region **Bangalore (BLR1)**, image **Ubuntu 24.04 LTS**, size **CPU-Optimized → 4 vCPU / 8 GB**.
3. **Authentication → SSH Key → New SSH Key**. In your Mac Terminal run `ssh-keygen -t ed25519` (press Enter three times), then `cat ~/.ssh/id_ed25519.pub`, copy the output into the box, and name it `mac`.
4. Click **Create Droplet** and copy its **IP address**.
5. Connect and set it up:
   ```bash
   ssh root@<droplet-ip>
   curl -fsSL https://get.docker.com | sh
   apt-get install -y make python3-venv python3-pip postgresql-client
   snap install k6 || (curl -sL https://dl.k6.io/key.gpg | gpg --dearmor -o /usr/share/keyrings/k6.gpg && echo "deb [signed-by=/usr/share/keyrings/k6.gpg] https://dl.k6.io/deb stable main" > /etc/apt/sources.list.d/k6.list && apt-get update && apt-get install -y k6)
   git clone https://github.com/Sagnik120/SlotGuard.git && cd SlotGuard
   docker compose up --build -d
   python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
   export SLOTGUARD_DATABASE_URL=postgresql+asyncpg://slotguard:slotguard@localhost:5432/slotguard
   PATH=$PWD/.venv/bin:$PATH BASE_URL=http://localhost ./bench/run_matrix.sh   # ~45-60 min
   ```
6. Copy the results back to your Mac (run this **on your Mac**):
   ```bash
   scp -r root@<droplet-ip>:SlotGuard/bench/results ./bench/results-vm
   ```
7. Update the README benchmark tables and the **Environment** line (`DigitalOcean CPU-Optimized 4 vCPU / 8 GB, Ubuntu 24.04, Docker limits from docker-compose.yml`).
8. **Destroy the droplet** when done (Droplet page → **Destroy**) so it stops billing.

---

## Part G: Tag a release

1. On GitHub: repo page → **Releases** (right sidebar) → **Create a new release**.
2. **Choose a tag** → type `v1.0.0` → **Create new tag**.
3. Title: `v1.0.0: six strategies, measured`. In the description, paste the "v1.0.0" section of `CHANGELOG.md`.
4. Click **Publish release**.

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| `docker compose up` says port 5432/6379/80 is in use | another Postgres/Redis/web server is running. Stop it (`brew services stop postgresql@18 redis`) or change the left-hand port in `docker-compose.yml` (e.g. `"5433:5432"`) |
| Tests are all "skipped" | the test DB isn't reachable. Check `SLOTGUARD_TEST_DATABASE_URL` and that `slotguard_test` exists |
| Render logs: `ssl` / `sslmode` error | the URL must use `?ssl=require` (asyncpg), not `?sslmode=require` |
| Render logs: `prepared statement ... does not exist` | you used Neon's *pooled* URL. Copy the direct one (pooling OFF) |
| `/readyz` shows `"redis": false` | check `SLOTGUARD_REDIS_URL` starts with `rediss://` for Upstash. The app still works (degraded mode) |
| `temporal_pk` missing from the strategy list | your Postgres is older than 18; expected |
| k6 `connection reset by peer` on Mac | `sudo sysctl -w kern.ipc.somaxconn=4096`, or run k6 on the Linux VM |
