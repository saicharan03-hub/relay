.PHONY: install test test-pg run build docker loadtest
install:
	cd backend && python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
	cd frontend && npm install
test:
	cd backend && .venv/bin/python -m pytest
build:
	cd frontend && npm run build
run: build
	cd backend && .venv/bin/python run.py
docker:
	docker compose up --build
loadtest:
	cd backend && .venv/bin/python scripts/loadtest.py --jobs 2000 --workers 8
test-pg:
	cd backend && RELAY_TEST_PG_URL=postgresql+psycopg://relay:relay@localhost:5432/relay .venv/bin/python -m pytest
