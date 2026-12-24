# Deploy it on Render (free, no card)

Two paths. Path A is five clicks and reads the settings from `render.yaml`. Path B is the same thing
done by hand. Either way you end up with a public URL and a public repo link for the form.

Time: about 10 minutes, most of it waiting for the first build.

---

## 0. Get the code onto GitHub first

Render deploys from a GitHub repo, so the repo has to exist before either path.

1. On GitHub: **New repository** -> name it `sure-credit-health` -> **Public** -> do **not** add a
   README or .gitignore -> **Create repository**.
2. In a terminal, inside the project folder:

```bash
cd sure-credit-health
git init -b main
git add .
git commit -m "SURE credit health engine: FastAPI, Postgres, React"
git remote add origin https://github.com/YOUR-USERNAME/sure-credit-health.git
git push -u origin main
```

If `git push` asks for a password, GitHub wants a token, not your password: **Settings -> Developer
settings -> Personal access tokens -> Tokens (classic) -> Generate new token**, tick `repo`, and paste
the token as the password.

Check before you push: `git status --short` should list source files, and `git ls-files web/dist`
should print the built front end. If `web/dist` is missing from the commit, a global gitignore ate
it; run `git add -f web/dist` and commit again.

---

## Path A: Blueprint (recommended, five clicks)

1. Go to <https://dashboard.render.com> and sign up with **GitHub**. No card is asked for on the free
   tier.
2. Click **New** (top right) -> **Blueprint**.
3. Pick the `sure-credit-health` repo -> **Connect**.
4. Render reads `render.yaml` and shows one web service (`sure-credit-health`) and one database
   (`sure-db`). Type a Blueprint name if it asks, leave everything else alone -> **Apply**.
5. Watch the log. The database is created first, then the service builds (`pip install -r
   requirements.txt`, about 1 minute), then starts.

When the log says `Uvicorn running on http://0.0.0.0:10000`, it is live.

You do **not** need to set `DATABASE_URL` by hand on this path: `render.yaml` wires the database's
connection string into the service.

---

## Path B: by hand (no Blueprint)

Use this if the Blueprint button is not there or you want to see each piece.

**B1. Create the database**

1. Dashboard -> **New** -> **Postgres**.
2. Name: `sure-db`. Region: **Singapore**. Postgres version: **16**. Instance type: **Free**.
3. **Create Database**, wait until the status is **Available** (about a minute).
4. On the database page, find **Connections** -> copy the **Internal Database URL**. It starts with
   `postgres://`. Keep this tab open.

**B2. Create the web service**

1. Dashboard -> **New** -> **Web Service**.
2. Connect the `sure-credit-health` repo.
3. Fill in exactly:
   - **Name**: `sure-credit-health` (this becomes your URL: `https://sure-credit-health.onrender.com`)
   - **Language**: `Python 3`
   - **Region**: `Singapore` (must match the database)
   - **Branch**: `main`
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `python scripts/init_db.py --if-empty && python -m uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - **Instance Type**: `Free`
4. Scroll to **Environment Variables** -> **Add Environment Variable** twice:
   - `DATABASE_URL` = the Internal Database URL you copied
   - `SURE_DEMO_CUSTOMER` = `SF-1043`
5. **Create Web Service**.

---

## How to tell it worked

Three checks, in order:

1. **The log.** After the build you should see a table of twelve customers and then
   `Uvicorn running on http://0.0.0.0:10000`. On the very first boot the log also shows
   `schema: created 11 tables` and `seeded: 12 customers`. On later boots it says
   `already seeded: 12 customers, nothing to do` and starts in a couple of seconds.
2. **Health.** Open `https://YOUR-SERVICE.onrender.com/health`. You should get
   `{"status":"ok","model_version":"v3","as_of":"..."}`.
3. **The app.** Open `https://YOUR-SERVICE.onrender.com/`. You should see a score of **647** for
   Nisha Kapoor, six factors, and the 90-day plan. Then `https://YOUR-SERVICE.onrender.com/admin`
   for the twelve-file console. Click a row; the inspector fills in. Mark a step done and the score
   moves.

That URL and the GitHub repo link are what the form wants.

---

## What "free" means here, so nothing surprises you

- A free web service **spins down after 15 minutes without traffic** and takes **about a minute** to
  wake up. The first visit after a quiet spell shows a Render loading page, then the app. If you are
  opening it in front of someone, open it once a minute or two beforehand.
- A free Postgres instance **expires 30 days after creation**. Enough for the interview; not enough
  to leave running for a month.
- Free web services get **750 instance hours a month**, which one always-on service does not exceed.
- The disk is **ephemeral**: files written to it are lost on redeploy. Everything here lives in
  Postgres, so nothing is lost. Re-seeding is automatic on a fresh database.

---

## If something goes wrong

| Symptom | Cause and fix |
| --- | --- |
| Build fails on `psycopg2` | It should not: the requirement is `psycopg2-binary`, which ships wheels. Check you pushed the current `requirements.txt`. |
| Build fails on Python version | `.python-version` pins 3.12. If Render ignored it, add an environment variable `PYTHON_VERSION` = `3.12.7`. |
| Log: `could not connect to server` | `DATABASE_URL` is missing or is the **external** URL. Use the Internal Database URL, and make sure the database is in the same region. |
| Log: `relation "customer" does not exist` | The start command is not the one above; the init step must run before uvicorn. |
| App loads but the page is blank | `web/dist` did not get committed. `git add -f web/dist`, commit, push. |
| `502` on first visit | It is spinning up. Wait 60 seconds and reload. |
| Page says "Could not reach the API" | The service is down or restarting; check the log for a traceback. |
| Everything works locally but not on Render | Compare the start command and `DATABASE_URL` character by character with Path B step 3. |

---

## Redeploying after a change

`git push` to `main` is the deploy. Render rebuilds and restarts automatically. If you changed the
front end, run `cd web && npm run build` first and commit the new `web/dist`, because Render does not
run Node for this service.
