# AI-Based Smart Campus Energy System

A modular foundation for a future system to monitor campus electricity use, forecast consumption, and support energy optimization. The project keeps the React frontend, Flask API, MySQL schema, and machine-learning code separate so smart-meter and IoT integrations can be added later.

> This is a starter scaffold. It contains no approved production models or
> Gemini integration. An explicitly generated experimental forecast is not an
> approved model or operational prediction.

## Project structure

```text
frontend/                 React + Vite application
  src/
    assets/               Static assets
    components/           Reusable UI components
    hooks/                Reusable React hooks
    layouts/              Page layouts
    pages/                Route-level screens
    services/             API clients and frontend integrations
    styles/               Global and shared styles
backend/                  Flask API and Python services
  app/
    database/             MySQL schema
    chatbot/              Future chatbot integration
    ml/                   Future data processing and model code
    models/               Application data models
    routes/               Flask API routes
    services/             Application/business services
    utils/                Shared backend utilities
  tests/                  Backend tests
  uploads/                Local uploaded files (ignored by Git)
dataset/
  raw/                    Source data (ignored by Git)
  processed/              Derived data (ignored by Git)
  sample/                 Reserved for explicitly approved public examples
trained_models/            Model artifacts (ignored by Git)
reports/                   Generated reports
docs/                      Project and technical documentation
research/                  Research notes and references
```

## Requirements

- Node.js and npm
- Python 3.10+
- MySQL 8.0.16+

## Setup

### Backend

From the repository root:

```bash
cd backend
python -m venv .venv
source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env          # Windows: copy .env.example .env
python run.py
```

The Flask API listens on `http://127.0.0.1:5000` by default. `GET /api/health` checks that Flask is responding, and `GET /api/health/database` checks database connectivity (`200` when connected, `503` when unavailable).

Set the MySQL connection values and other local settings in `backend/.env`. The SQLAlchemy engine uses the `mysql+mysqlconnector` driver and configurable connection-pool settings. Do not commit `.env` or put backend secrets in frontend files.

### Database

Create the starter schema using a MySQL client:

```bash
mysql -u your_mysql_user -p < backend/app/database/schema.sql
```

The schema creates the database and empty tables only; it inserts no records. Configure the matching connection values in `backend/.env`.

The Flask application connects to an existing schema when a database-backed request is made; app startup does not create or modify tables. Run the backend tests from `backend/` with `python -m unittest discover -s tests`.

### Read-only dataset validation

Phase 2A can validate Excel/CSV inputs and write a JSON report plus an import
preview without connecting to MySQL:

```bash
cd backend
python -m app.cli.validate_dataset
```

See [docs/DATA_VALIDATION.md](docs/DATA_VALIDATION.md) for supported inputs,
validation rules, report contents, and schema-mapping limitations. These
validation outputs are ignored by Git.

### Read-only energy calculations

Phase 1 can calculate grid/solar energy and bill reconciliations from the
validated source data without database writes:

```bash
cd backend
python -m app.cli.calculate_energy
```

See [docs/ENERGY_CALCULATIONS.md](docs/ENERGY_CALCULATIONS.md) for calculation
rules, evidence handling, report output, and limitations.

### Experimental monthly forecast

An explicit command can compare chronological baselines and produce an
experimental November 2026 net-consumption forecast without database writes:

```bash
cd backend
python -m app.ml.experimental_monthly_forecast
```

See [docs/ML_EXPERIMENTS.md](docs/ML_EXPERIMENTS.md) for eligibility, evaluation,
model selection, outputs, and limitations. The experimental report and
evaluation CSV are kept separate from approved production model artifacts.

### Controlled production model lifecycle

Production candidate training, explicit promotion, and rollback are governed
by the hash-bound evidence and operator approval gates documented in
[docs/PRODUCTION_MODEL_LIFECYCLE.md](docs/PRODUCTION_MODEL_LIFECYCLE.md).
Current data has no verified, approved observations, so production training is
blocked.

### Frontend

From the repository root:

```bash
cd frontend
npm install
npm run dev
```

Vite prints the local development URL after startup. The frontend is a minimal shell and does not yet call the API.

## Development notes

- Keep credentials in environment variables; `backend/.env.example` contains placeholders only.
- Do not treat demo, random, or hardcoded values as real meter data or predictions.
- Put future model training and inference in `backend/app/ml/`; keep model artifacts out of version control.
- Add IoT and smart-meter ingestion through backend routes/services rather than coupling devices to the UI.
- Gemini requests should be implemented server-side when that feature is added; no Gemini key or chatbot integration is included yet.
