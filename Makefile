.PHONY: db seed api web test build

db:            ## start Postgres in Docker
	docker compose up -d db

seed:          ## create the schema and seed the twelve-customer book
	python3 scripts/init_db.py

api:           ## run the API (and the built front end) on :8000
	uvicorn app.main:app --reload --port 8000

web:           ## run the front end dev server on :5173 (hot reload)
	cd web && npm run dev

build:         ## rebuild the front end into web/dist
	cd web && npm install && npm run build

test:          ## engine parity plus API tests (needs Postgres)
	python3 -m pytest tests -q
