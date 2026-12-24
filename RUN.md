# Run it

Needs: macOS with Python 3.10 or newer, and either Docker Desktop or a local Postgres 14+.

## The one command

```bash
./run.sh
```

If the unzip dropped the executable bit, run `bash run.sh` instead.

Then open:

- customer app: http://localhost:8000/
- admin console: http://localhost:8000/admin

`run.sh` creates `.venv`, installs the Python dependencies, starts Postgres in Docker, creates and
seeds the schema, and serves the API plus the built front end on port 8000. It is safe to run twice:
the seed step is skipped when the book is already there.

## By hand, if you would rather see each step

```bash
docker compose up -d db
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python3 scripts/init_db.py
uvicorn app.main:app --port 8000
```

`scripts/init_db.py` drops and rebuilds the demo schema, then scores all twelve files. Run it again
whenever you want the book back to its starting state.

## Without Docker

```bash
brew install postgresql@16
brew services start postgresql@16
createdb sure
export DATABASE_URL="postgresql://$(whoami)@localhost:5432/sure"
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python3 scripts/init_db.py
uvicorn app.main:app --port 8000
```

The app defaults to `postgresql://sure:sure@127.0.0.1:5432/sure`, which is what `docker-compose.yml`
creates. `DATABASE_URL` overrides it.

## Editing the front end

The built front end is committed in `web/dist`, so nothing is needed to run it. To change it:

```bash
cd web
npm install
npm run dev      # http://localhost:5173, proxies /v1 to the API on :8000
npm run build    # writes web/dist, which uvicorn then serves
```

## Checks

```bash
pytest tests -q                  # 15 tests: the three headline numbers, then the API end to end
curl -s localhost:8000/health    # {"status":"ok",...}
```

The API tests need a reachable Postgres. They create and use a separate `sure_test` database, so they
never touch the demo book. Without a database they skip rather than fail.

## If it does not start

| Symptom | Fix |
| --- | --- |
| `Address already in use` | `PORT=8010 ./run.sh` |
| `psycopg2` fails to build | `pip install psycopg2-binary` |
| `password authentication failed` | point `DATABASE_URL` at your Postgres |
| Page loads but says "Could not reach the API" | the API is not on :8000; start uvicorn |
| `customer not found` | `python3 scripts/init_db.py` re-seeds |
