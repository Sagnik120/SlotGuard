# SlotGuard: what to check, and how you know it works

This guide is a click-by-click tour of the web app. Every step says **what to do** and **what you should see**. If you see what the guide describes, that part works. Plan for 30–40 minutes the first time.

You need nothing except a browser. Do the setup in [SETUP_GUIDE.md](SETUP_GUIDE.md) Part 1 first (GitHub, diagram, live demo), then come back here.

- **Sections 0–6** check the full app on your Mac (<http://localhost>). Nothing there calls a paid service or an external API.
- **Section 7** is a short check of your free live demo (Neon + Upstash + Render). It is kept short on purpose, so it uses little of the Upstash free allowance.

> **Times** are shown in the site time zone **Asia/Kolkata**. Demo bookings are generated around *today*, so the dates on your screen will differ from the screenshots in `docs/images/`.

---

## 0. Start the app

The app is already built. Pick **one** of the two ways below.

### Option A: Docker (recommended; this is how it was last verified)

1. Open **Docker Desktop** (Applications → Docker). Wait until the whale icon in the top menu bar stops animating.
2. Open **Terminal** (`Cmd + Space`, type `Terminal`, press Enter) and paste these two lines:
   ```bash
   cd "/Users/shrustijain/Documents/Off Campus Placement/SlotGuard"
   docker compose up --build -d
   ```
   The first build takes 3–5 minutes. Later starts take seconds.
3. Run `docker compose ps`. **You should see** eight services. `api-1`, `api-2`, `postgres` and `redis` should say `(healthy)`.
4. Open <http://localhost> in Chrome or Safari.

If `docker` is "command not found", Docker Desktop is not on your PATH yet. Run `export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"` and try again.

### Option B: without Docker (one Python process)

Use this only if Docker is not available. It needs PostgreSQL and Redis from Homebrew (see `SETUP_GUIDE.md`, Part 2, step 2.2).
```bash
cd "/Users/shrustijain/Documents/Off Campus Placement/SlotGuard"
SLOTGUARD_RUN_WORKERS_IN_API=true .venv/bin/uvicorn app.main:app --port 8000
```
Then open <http://localhost:8000>. In the rest of this guide, replace `http://localhost` with `http://localhost:8000`.

### Quick automatic check (optional, 3 seconds)

Before clicking around, you can let a script test every flow for you:
```bash
.venv/bin/python scripts/smoke_e2e.py --base http://localhost
```
**You should see** `51 passed, 0 failed` at the end. Every line reads `PASS` or `FAIL` with a short reason. The manual checks below show you the same things with your own eyes.

---

## 1. Landing page (<http://localhost>)

| # | Do this | You should see | What it proves |
|---|---|---|---|
| 1.1 | Open the page | Headline **"Book shared spaces. Never double-book."** and a booking-calendar preview on the right | The React app is served by the API |
| 1.2 | Look at the dark band under the hero | Four numbers: **confirmed bookings**, **bookable spaces** (16), **double-bookings prevented**, and **0 overlapping bookings (live SQL audit)** | The landing page reads live data. The last number comes from a SQL query that looks for overlapping bookings in the database, run when you load the page |
| 1.3 | Scroll to **"Two clicks, one millisecond apart, one room."** | A timeline: Asha and Rahul both read "free", both insert; "with SG" only one wins | The problem the project solves |
| 1.4 | Scroll to **"Seven layers between a click and a confirmed slot"** | Seven icons from *Admission* to *Idempotent consumer* | The request path |
| 1.5 | Scroll to **"Race 25 people for one slot"**, then click **Start the race** | After about a second, two panels fill in. **Left (naive code, on its own):** a big red number (about 20) of bookings for one slot, a large overlapping-pairs number (about 190), and a red **double-booked** badge. **Right (same code, inside SlotGuard):** **1** booking, **0** overlapping pairs, a green **invariant held** badge, and a note that most of the losers were "caught by the database" | **The core idea, live on your server.** The same buggy code double-books on an unprotected table, and the database's exclusion constraint stops it on the real table |
| 1.6 | Click **Start the race** again with the slider at 50 | Same pattern with bigger numbers on the left; the right stays at 1 and 0 | It is not luck |
| 1.7 | Scroll to **"Six strategies, one invariant, real numbers"** | A table of six strategies with p95 latency, goodput, retries and a green **0** under *Double-bookings* for all except **Naive** (red, about 190 pairs) | The committed benchmark results (`bench/results/matrix.json`) |
| 1.8 | Footer → **API reference** | Swagger UI at `/docs` listing every endpoint | The API is documented |

---

## 2. Sign in

| # | Do this | You should see |
|---|---|---|
| 2.1 | Top right → **Sign in** | Login form on the left and two cards: **Demo member** and **Demo admin** |
| 2.2 | Type `demo@slotguard.dev` with a **wrong** password, then click **Sign in** | A red error, "wrong email or password", and you stay on the page |
| 2.3 | Type `demo@slotguard.dev` / `slotguard-demo` and sign in | You land on the member **Dashboard**: "Good morning/afternoon/evening, Demo" |
| 2.4 | Bottom-left → the sign-out arrow next to *Demo Member* | Back to the landing page |
| 2.5 | **Sign in → Demo admin** card | You land on the admin **Overview**, and the sidebar says *OPERATIONS* |
| 2.6 | While signed in as admin, change the address bar to `http://localhost/app` | The member app also works for an admin |
| 2.7 | Sign out, then open `http://localhost/admin` directly | You are sent to the login page (admin pages need an admin) |
| 2.8 | Sign in as **Demo member**, then open `http://localhost/admin` | You are sent back to the member app (a member cannot see admin pages). The API also refuses with `403` |
| 2.9 | Open a **private/incognito window** → `http://localhost/register` → create an account (any name, an email like `rahul@example.com`, a password of 8+ characters) | You are signed in as the new member. **Keep this window open for section 4** |

---

## 3. Member app (signed in as **Demo member**, normal window)

### 3.1 Dashboard
**You should see:** four tiles (*Upcoming*, *This month*, *Spaces used*, *Active holds*), a purple **NEXT UP** card with your next booking, **Upcoming bookings**, **Free right now**, and **Browse by type** chips. The numbers are real: they come from `/api/v1/me/summary`.

### 3.2 Find a space
1. Sidebar → **Find a space**.
2. **You should see** 16 cards: meeting rooms, focus desks, GPU nodes, lab benches, an exam hall, studios and equipment. Each card shows *Free now* or the next free time, plus a *busy today* meter.
3. Use the type chips, the search box (*Search by name, floor or feature…*) and the **Free now** checkbox. **The list should narrow** as you type or click.

### 3.3 Book a slot
1. Open **Focus Desk D-12** (or any space).
2. **You should see** the space's details (location, capacity, opening hours, maximum booking length, slot size), a row of days, and a grid of time slots. Each slot is *free* (white), *taken* (grey stripes), *yours* (purple), *on hold* (amber) or *past*.
3. Click a day 2–3 days ahead, then click a **free** slot. It turns dark (*Selected*). Click a later free slot on the same day to extend the range.
4. Type a title, e.g. `Sprint planning`.
5. Click **Book now**.
6. **You should see** a green toast and a confirmation card with **Add to calendar**, **My bookings** and **Book another**. The slot in the grid turns **purple (Yours)**.
7. Open **Under the hood** on the confirmation card. **You should see:** `POST /api/v1/bookings`, **201**, Strategy **constraint**, Retries **0**, an **Idempotency** key and a **Request id**.
8. Click **Send it again (same key)**. **You should see** *Replayed: yes* and the **same booking id**, with no second booking. This is the idempotency key: a double-click or a network retry can never book twice.

### 3.4 Hold, then confirm
1. Select another free slot → **Hold for 5:00 while I decide**.
2. **You should see** a **Slot on hold** card with a live countdown, plus **Confirm booking** and **Release** buttons. The grid shows the slot as yours, on hold.
3. Click **Confirm booking**. **You should see** it become a normal confirmed booking.
4. Try again and click **Release** instead. **The slot becomes free again.**
5. (Optional) Hold a slot and wait for the countdown to reach zero. The card says it expired, and the background *sweeper* frees the slot.

### 3.5 Weekly repeat (all or nothing)
1. Select a free slot → **Repeat** → **Weekly, 4 weeks (all or nothing)** → **Book 4 weeks**.
2. **You should see** 4 bookings created in one go (check **My bookings**). If any one of the 4 weeks is already taken, **none** are booked and you get a clear error: the series is one database transaction.

### 3.6 My bookings
1. Sidebar → **My bookings**. Use the *Upcoming / Past / Cancelled* tabs.
2. **Reschedule:** on an upcoming booking click **Reschedule**, pick a new free slot, then click **Move booking**. **You should see** the new time. If the new time is taken, the booking stays where it was (a single atomic `UPDATE`, checked by the constraint).
3. **Add to calendar:** click the calendar icon. A `.ics` file downloads. Double-click it and macOS Calendar shows the event.
4. **Cancel:** click the **X** → **Cancel booking**. The booking moves to *Cancelled*, and the slot is free again in **Find a space**.

### 3.7 Notifications
Sidebar → **Notifications**. **You should see** one entry per booking event (*booking.confirmed*, *booking.cancelled*, …). Each entry shows three steps: **committed → published → delivered**, with times. Delivery happens a second or two after the booking. This is the *transactional outbox*: the event is saved in the same transaction as the booking, then a worker publishes and delivers it exactly once.

### 3.8 Profile
Sidebar → **Profile**: change your display name and click **Save** (the sidebar updates). **API access** shows your sign-in token and a ready-made `curl` command you can paste into Terminal to call the API as yourself.

---

## 4. Prove that double-booking is impossible (two windows)

This is the most important check. Put the two windows side by side.

| Window | Signed in as |
|---|---|
| Normal window | **Demo member** |
| Private/incognito window | the account you registered in step 2.9 |

1. In **both** windows open the **same space** and the **same day**.
2. In **both** windows select the **same free slot**. Don't click Book yet.
3. Click **Book now** in the normal window. It succeeds (purple).
4. Within 15 seconds, before the second window refreshes, click **Book now** in the private window.
5. **You should see** in the private window: **"Just taken by someone else."** The grid refreshes and that slot is now *taken*. Nobody was charged twice; only one booking exists.
6. Repeat with **Hold for 5:00** in one window and **Book now** in the other. The second person is refused, because a hold blocks the slot exactly like a booking.
7. Signed in as admin, **Overview → Contention hotspots** and **Conflict center → Most contested spaces** now show that space with a count. Each refused attempt was counted.

**Why this works:** the database itself (a PostgreSQL *exclusion constraint* on the booking's time range) refuses any second booking that overlaps an existing one, no matter how close together the clicks are.

---

## 5. Admin console (sign in with **Demo admin**)

### 5.1 Overview
**You should see:**
- KPI tiles (active spaces, members, next 7 days, active holds, conflicts prevented, …).
- An **integrity** line showing `bookings: 0`, the live overlap audit.
- **Bookings per day** for the past and next 14 days, and **Infrastructure** (database pool, Redis, outbox backlog, dead letters).
- A **When people book** weekday × hour heatmap.
- **Contention hotspots**, **Utilisation by space** and **Booking patterns**.

### 5.2 Strategy & switches (the control room)
1. **You should see** six strategy cards: **Exclusion constraint** (*active*), Pessimistic row lock, Advisory lock, Optimistic CAS, SERIALIZABLE (SSI) and Naive (*demo only*). Each card shows *Good at*, *Costs* and benchmark numbers.
2. Click **Make active** on **Pessimistic row lock**. A toast confirms it, and the card now says *active*.
3. Go to the member app (sidebar → **Open member app**), book a slot, and open **Under the hood**. **Strategy should say `pessimistic`.** The switch took effect without a restart.
4. Back in the admin console, make **Naive** active and book again as a member. It still works, and you still can't double-book: the constraint is the backstop under every strategy. **Make Exclusion constraint active again** when you're done.
5. **Maintenance mode:** turn it on. In the member app a banner says bookings are paused, the **Book now** button is disabled, and the API answers `503`. Viewing still works. **Turn it off again.**
6. **Waiting room:** turn it on, then book as a member. **You should see** a waiting-room screen with your queue position for a moment, then the booking goes through. Turn it off.
7. **Rate limiter:** when it is on, a Redis token bucket limits how fast each user can write. Normal clicking is unaffected. If you hammer a button, the API answers `429` with *Retry-After*; the app waits and retries automatically, and only shows a "too busy" error if it keeps happening.
8. **Hold duration:** change it to 2 minutes, and a new hold counts down from 2:00. Set it back to 5:00.
9. **Reset demo bookings** → confirm. The demo bookings are regenerated around today (accounts and spaces are kept).
10. Every change you made appears in **People & audit → Audit log** (who, what, from → to).

### 5.3 Race lab
1. **Arena:** pick **Lab: no constraint**. Leave all strategies selected. **Contenders** = 30.
2. Click **Race 7 strategies** (or however many are selected).
3. **You should see** one bar per strategy. **Naive** has a big red *double-booked* section and a red *N overlaps* badge. **Every other strategy** has exactly **1** green winner, grey clean 409s and a green **0 overlaps** badge. Optimistic and SERIALIZABLE show retries.
4. A yellow banner says the lab table now holds overlapping bookings, with a **Conflict center** button.
5. Switch the arena to **Production: constraint backstop** and race **Naive** only. **You should see** 1 winner, 0 overlaps, and in **Run history** a **Caught by DB** count. The app logic let the race through and the database stopped it.

### 5.4 Conflict center
1. Open it after a naive race in the lab arena. The **Lab table** tab shows **N overlapping pairs across M resources**, plus a table of pairs (Booking A, the earlier one, vs Booking B).
2. Click **Cancel #…** on one row. That one booking is cancelled and the pair disappears.
3. Click **Resolve all (first come, first served)** → **Resolve**. **You should see** *No overlaps in bookings_lab*. The earliest booking of each clash was kept and the rest were cancelled, in one transaction. The action is written to the audit log.
4. **Production** tab: **No overlaps in bookings.** It can never have any. **PG18 temporal**: also none.

### 5.5 Performance
1. **You should see** live counters (refreshed every 3 s): *Booking attempts*, *Backstop catches*, *Cache hit ratio*, *Lock waiters*, then **Strategies, live** (created / conflict / replayed / retries / DB catches / p50 / p95 / p99), **HTTP routes** (requests, 4xx, 5xx, p95) and **Backpressure** (pool usage, admission, worker counters).
2. Make a few bookings or run the race lab, and the numbers go up.
3. Scroll down: **Benchmark matrix** charts (p95 and goodput by strategy and contention) and **"Naive, measured: how often does it double-book?"**.

> With Docker there are **two** API copies behind Nginx, and each page load may hit either one. The live numbers are per copy, so they can jump between refreshes. That's expected. Grafana (<http://localhost:3000>) adds the two together.

### 5.6 Bookings & holds
- **Bookings:** filter by status and space, and cancel any booking (with a reason; the member gets a notification).
- **Holds:** live countdowns. **Run sweeper now** expires overdue holds immediately ("Sweeper expired N holds").

### 5.7 Spaces
1. Click **New space** → name `Test Room`, type *Meeting room*, capacity 4, opening hours 09:00–18:00, max 2 h, 30-minute slots → **Save**.
2. **You should see** it in the list, and as a member in **Find a space**, with slots only between 09:00 and 18:00.
3. Click **Edit** → make it inactive → **Save**. It disappears from the member catalog.
4. Try closing hours earlier than opening hours. **Save is refused** with a clear message.

### 5.8 Event outbox
**You should see** a pipeline strip (outbox → relay → Redis stream → consumer) and counters for *Pending*, *Published*, *Failed* and *Dead*, then the latest events with their attempts. **Run relay now** publishes pending events immediately. **Requeue all dead** retries dead-lettered events (usually there are none).

### 5.9 People & audit
- **People:** every user with their booking counts. Change the *Demo Member*'s role to **admin**, sign in again as the member, and the admin console appears. Change it back to **member**. You cannot demote yourself: your own role box is disabled.
- **Audit log:** every admin action from this tour (strategy changes, switches, resolves, role changes, demo reset).

---

## 6. Operations pages (Docker only)

| URL | You should see |
|---|---|
| <http://localhost/docs> | Swagger UI. Try `GET /api/v1/meta` → **Try it out** → **Execute** and you get a 200 |
| <http://localhost/readyz> | `{"db": true, "redis": true, ...}` |
| <http://localhost/metrics> | Prometheus text metrics (`booking_attempts_total`, …) |
| <http://localhost:9090/targets> | Prometheus: two `slotguard-api` targets, both **UP** |
| <http://localhost:3000> | Grafana (`admin` / `admin`, then **Skip**) → **Dashboards** → **SlotGuard**. The panels move while you use the app or run the race lab |

---

## 7. Live demo check (your `onrender.com` link)

Do this after the local checks pass. Replace `YOUR-URL` with your Render address. Keep it brief: while the tab is open, the service stays awake and uses your Upstash allowance (see SETUP_GUIDE step 1.5). **Nothing here can cost money.**

| # | Do this | You should see | What it proves |
|---|---|---|---|
| 7.1 | Open `https://YOUR-URL.onrender.com` | The first visit after a quiet spell takes 30–60 s (the free service is waking up), then the landing page appears | Render built the image and serves the React app |
| 7.2 | Open `https://YOUR-URL.onrender.com/readyz` | `"db": true` and `"redis": true` | Neon and Upstash are both connected |
| 7.3 | Landing page → **Start the race** | Left: **double-booked**. Right: **1** booking, **0** overlaps, **invariant held** | The exclusion constraint works on Neon too |
| 7.4 | **Sign in → Demo member**, book one free slot, then open **Notifications** | The booking appears in **My bookings**. Within a few seconds the notification reaches **delivered** | The in-process workers and the Upstash stream work |
| 7.5 | Sign out → **Demo admin** → **Overview** | The four cards (Bookings today, Next 7 days, Conflicts prevented, Active holds) load, and under infrastructure **Redis** says **up** | The admin console works against Neon and Upstash |
| 7.6 (optional, once) | In Terminal: `.venv/bin/python scripts/smoke_e2e.py --base https://YOUR-URL.onrender.com` | `51 passed, 0 failed` | Every API flow works on the live stack |
| 7.7 | Upstash console → your database → **Usage** | A few thousand commands so far, well under the monthly allowance | You know how much allowance is left |
| 7.8 | Close the tab | After about 15 minutes Render puts the service to sleep, and Redis usage stops | Nothing keeps running when nobody visits |

If 7.2 shows `"redis": false`, check that the Upstash URL starts with `rediss://` (two s) and is the Redis URL, not the REST URL. The rest of the app still works in degraded mode.

---

## 8. Final checklist

Tick these off. If every box is ticked, the app works end to end.

- [ ] Landing page loads; the live race shows **double-booked** on the left and **invariant held** (1 booking, 0 overlaps) on the right
- [ ] Demo member and demo admin sign-in work; a wrong password is refused; registering a new account works
- [ ] A member can book, hold → confirm, release, book weekly, reschedule, cancel and download `.ics`
- [ ] **Two windows, same slot: only one booking succeeds; the other sees "Just taken by someone else."**
- [ ] Notifications show committed → published → delivered
- [ ] Switching the strategy in the admin console changes *Strategy* under **Under the hood**, with no restart
- [ ] Maintenance mode blocks booking and allows viewing
- [ ] Race lab: naive double-books in the lab arena; every other strategy has 0 overlaps; naive in the production arena is **caught by the DB**
- [ ] Conflict center **Resolve all** brings the lab table back to 0 overlaps
- [ ] Performance page numbers move when you use the app
- [ ] `scripts/smoke_e2e.py` prints `51 passed, 0 failed`
- [ ] **Live demo:** the link opens, `/readyz` shows db and redis `true`, the race shows **invariant held**, and a demo booking works
- [ ] **Upstash Usage** is well under the monthly allowance

---

## 9. If something looks wrong

| What you see | What to do |
|---|---|
| The page says "frontend not built" | Run `make web` (needs Node 20), or rebuild Docker: `docker compose up --build -d` |
| Login works but the space list is empty | Demo data seeds when the app starts. Restart it (`docker compose restart api`) or, as admin, use **Strategy & switches → Reset demo bookings** |
| Notifications never show *delivered* | The worker isn't running. Docker: `docker compose ps` (look for `worker`). Option B: start with `SLOTGUARD_RUN_WORKERS_IN_API=true` |
| `docker compose up` says a port (80, 5432, 6379, 3000) is in use | Another program is using it. Quit it, or change the left number of that port in `docker-compose.yml`, e.g. `"8080:80"`, then use `http://localhost:8080` |
| Performance numbers jump around | Two API copies behind Nginx; see the note in 5.5 |
| You changed code and see no difference | Docker reuses the old image. Run `docker compose up --build -d` |
| Live demo: very slow first load | Normal on the free plan. The service was asleep and takes 30–60 s to wake |
| Live demo: `/readyz` shows `"redis": false` | Check the `rediss://` URL in Render's environment variables, and the Upstash **Usage** tab. If the month's allowance is used up, Redis is off until it resets. Booking still works, and nothing is billed |
| Live demo: build failed on Render | Open the Render **Logs** tab and read the last 30 lines. The most common causes are a typo in an environment variable, or Neon's *pooled* URL instead of the direct one (see SETUP_GUIDE troubleshooting) |
| Anything else | `docker compose logs api --tail 50` shows the server log. Every error message in the app includes a **request id** that you can search for in that log |
