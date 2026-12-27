# HydroGrid PINO Backend

Backend API for **HydroGrid PINO**, a physics-informed neural operator (PINO) platform for hydrological forecasting, cascade hydropower modelling, and dispatch optimisation in Kenya's Seven Forks cascade.

The project aims to combine physics-informed machine learning with hydrological data and operational modelling to support better water-resource and hydropower management decisions.

> **Development status:** The backend foundation and Tana basin weather forecast ingestion pipeline are implemented. The project is being developed incrementally, with hydrological modelling, PINO forecasting, cascade simulation, and dispatch optimisation forming subsequent development areas.

## Technology Stack

| Component                 | Technology                  |
| ------------------------- | --------------------------- |
| Language                  | Python 3.14                 |
| Backend framework         | Django 6.1.4                |
| API framework             | Django REST Framework       |
| Database                  | PostgreSQL 17 + PostGIS 3.5 |
| Database driver           | Psycopg                     |
| Cache/Message Broker      | Redis 7                     |
| Spatial framework         | GeoDjango                   |
| API documentation         | drf-spectacular / OpenAPI   |
| Environment configuration | python-decouple             |
| WSGI server               | Gunicorn                    |
| Linting                   | Ruff                        |
| Formatting                | Black                       |
| Git hooks                 | pre-commit                  |

## Project Structure

```text
hydrogrid-pino-be/
├── apps/
│   ├── core/
│   ├── cascade/
│   ├── ingestion/
│   ├── hydrology/
│   ├── ml/
│   ├── dispatch/
│   ├── risk/
│   └── scenarios/
├── config/
│   ├── api/
│   └── settings/
│       ├── base.py
│       ├── dev.py
│       └── prod.py
├── tests/
│   ├── integration/
│   └── e2e/
├── .env.example
├── .gitignore
├── .pre-commit-config.yaml
├── manage.py
├── pyproject.toml
├── requirements.txt
├── requirements-dev.txt
└── README.md
```

### Application responsibilities

- **core** — Shared application functionality and common utilities.
- **cascade** — Dam and cascade configuration and relationships.
- **ingestion** — Hydrological and operational data ingestion.
- **hydrology** — Hydrological data processing and modelling.
- **ml** — PINO and machine-learning functionality.
- **dispatch** — Hydropower generation and dispatch optimisation.
- **risk** — Risk assessment and operational constraints.
- **scenarios** — Scenario configuration and simulation management.

Each Django application maintains its own `tests/` package for application-specific tests. The repository-level `tests/` directory is reserved for cross-application integration and end-to-end tests.

## Getting Started

### Prerequisites

Install the following before setting up the project:

- Python 3.14
- PostgreSQL 18 with PostGIS 3.6 or compatible versions
- Redis 7 or compatible version
- GDAL, GEOS and PROJ development libraries
- Git

### 1. Clone the repository

```bash
git clone <BACKEND_REPOSITORY_URL>
cd hydrogrid-pino-be
```

### 2. Create and activate a virtual environment

```bash
python3.14 -m venv venv
source venv/bin/activate
```

### 3. Install dependencies

For development, install the development requirements:

```bash
pip install -r requirements-dev.txt
```

This also installs the production dependencies defined in `requirements.txt`.

### 4. Configure environment variables

Create your local environment file:

```bash
cp .env.example .env
```

Update `.env` with your local configuration.

At minimum, configure:

- `SECRET_KEY` — A unique Django secret key.
- `DEBUG` — Enable debugging locally.
- `DJANGO_SETTINGS_MODULE` — Use `config.settings.dev` for development.
- `ALLOWED_HOSTS` — Hosts permitted to access the application.
- `DATABASE_URL` — PostgreSQL connection URL.

Generate a Django secret key with:

```bash
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

Copy the generated value into `.env`.

Ensure the PostgreSQL database and its user exist and have the necessary privileges before starting the application.

### 5. Apply database migrations

```bash
python manage.py migrate
```

### 6. Start the development server

```bash
python manage.py runserver
```

The API will be available at:

```text
http://127.0.0.1:8000/
```

## GeoDjango and GDAL dependencies

GeoDjango requires native spatial libraries, including GDAL, GEOS and PROJ.
PostgreSQL must also have the PostGIS extension installed and enabled.

### Ubuntu / Debian

Install the required system dependencies:

```bash
sudo apt update
sudo apt install -y \
    binutils \
    gdal-bin \
    libgdal-dev \
    libgeos-dev \
    libproj-dev
```

### macOS

```
brew install gdal geos proj
```

### Windows

WSL2 with Ubuntu is recommended for native GeoDjango development.

Ensure that the PostgreSQL instance has PostGIS installed and enabled.

## Redis

Redis is used as the project's local Redis service dependency.

On Ubuntu / Debian:

```bash
sudo apt install redis-server
sudo systemctl enable --now redis-server
```

Verify Redis is running

```bash
redis-cli ping
```

The local Redis connection URL is configured through REDIS_URL. Application-level Redis integration is configured separately.

## Background Task Processing

Celery and Redis handle asynchronous and scheduled data ingestion.

### Start the Celery worker

In a terminal with the virtual environment activated:

```bash
celery -A config worker -l info
```

### Start Celery Beat

In a separate terminal:

```bash
celery -A config beat -l info
```

Celery Beat must remain running for periodic tasks to execute.

### Weather forecast schedule

Weather forecast ingestion runs four times daily:

| Task                                  | Schedule (Africa/Nairobi)                               | Description                                                                           |
| ------------------------------------- | ------------------------------------------------------- | ------------------------------------------------------------------------------------- |
| ingestion.ingest_weather_forecast     | Hourly execution at minute 15 e.g. 00:15, 1:15, 2:15... | Downloads and processes the latest available Tana basin forecast.                     |
| ingestion.cleanup_forecast_data       | 03:30 daily                                             | Removes expired forecast records and associated data files.                           |
| ingestion.recover_stale_forecast_runs | Every 10 minutes                                        | Runs that have remained in PROCESSING beyond the configured timeout marked as failed. |

Each forecast ingestion run requests a 168-hour forecast and checks the latest available Tana basin forecast cycle. ECMWF IFS is attempted first, with NOAA GEFS as fallback.

To avoid redundant downloads and processing, the task skips forecast cycles that already have a completed or currently processing run for the same issue time and forecast horizon. Failed cycles remain eligible for retry during subsequent hourly checks.

Expired forecast records and associated data files are cleaned up daily at 03:30 Nairobi time.

The retention period is configured through `FORECAST_RETENTION_DAYS` (default: 30 days).

The worker and Beat scheduler should run as separate processes. Only one Beat scheduler should be active for this application to avoid duplicate periodic task dispatches.

### Stale forecast recovery

Forecast ingestion runs that remain in `PROCESSING` for longer than
`FORECAST_STALE_TIMEOUT_MINUTES` are automatically marked as `FAILED`
by the periodic recovery task.

The default timeout is 30 minutes and is configurable in Django settings.
This protects against abandoned processing records when a Celery worker
is terminated unexpectedly or otherwise fails to complete a task.

Recovery runs every 10 minutes through Celery Beat. Both the Celery worker
and Beat must be running for scheduled recovery to execute.

## API Documentation

The project uses OpenAPI through `drf-spectacular`.

| Resource       | Endpoint          |
| -------------- | ----------------- |
| Health check   | `/api/v1/health/` |
| OpenAPI schema | `/api/schema/`    |
| Swagger UI     | `/api/docs/`      |
| Django admin   | `/admin/`         |

### Health check

Send a GET request to:

```http
GET /api/v1/health/
```

Example response:

```json
{
  "status": "ok",
  "service": "HydroGrid PINO API",
  "version": "0.1.0"
}
```

This endpoint provides a basic indication that the API is running. It does not currently perform database or external-service health checks.

## Development

### Run tests

```bash
python manage.py test
```

### Run Django system checks

```bash
python manage.py check
```

### Validate the OpenAPI schema

```bash
python manage.py spectacular --validate
```

### Check code quality

Check linting with Ruff:

```bash
ruff check .
```

Apply Ruff linting:

```bash
ruff check . --fix
```

Check formatting with Black:

```bash
black --check .
```

Apply Black formatting:

```bash
black .
```

Install the Git hooks locally:

```bash
pre-commit install
```

Run all configured pre-commit hooks:

```bash
pre-commit run --all-files
```

The configured pre-commit hooks run Ruff and Black checks before commits.

## Environment and Security

- `.env` contains local environment variables and must never be committed.
- `.env.example` documents the required environment variables without exposing credentials.
- Development and production use separate Django settings modules.
  - Development settings module: `config/settings/dev.py`
  - Production settings module: `config/settings/prod.py`
  - Both development and production settings module inherit from: `config/settings/base.py`
- Production deployments must use a secure secret key, disable debug mode, configure allowed hosts, and enable appropriate HTTPS security settings.
- The API currently uses permissive DRF permissions and has no authentication implementation.

## Project Direction

HydroGrid PINO is intended to evolve into a decision-support platform combining:

1. Physics-informed neural operator forecasting for hydrological inflows.
2. Hydrological modelling and data integration across the Seven Forks cascade.
3. Dam and cascade digital-twin representations.
4. Hydropower generation and dispatch optimisation.
5. Scenario analysis and operational risk assessment.

These capabilities will be introduced incrementally as the backend project develops.
