# Enterprise Analytics Agent

Enterprise Analytics Agent is a local-first analytics system that connects to a PostgreSQL database, understands schema and business definitions, generates safe SQL from natural language, executes queries, explains results, visualizes outcomes, and evaluates itself through feedback and benchmark runs.

## Stack

- FastAPI backend
- Streamlit frontend
- PostgreSQL
- Ollama local model
- SQLAlchemy
- Optional LangGraph runtime for workflow orchestration
- Optional MLflow tracking for prompt and benchmark experiments

## Core Capabilities

- Database connection testing and temporary in-memory connection storage
- Schema scan with tables, columns, keys, indexes, row counts, and sample rows
- Semantic catalog for KPI formulas, business definitions, joins, and synonyms
- Natural-language question answering with SQL generation, validation, execution, charting, and explanation
- Analytics and root-cause workflows for comparison, contribution, ranking, and diagnosis
- Multi-agent orchestration with clarification, repair, execution, and reporting steps
- Feedback capture with corrected SQL and review/export tooling
- Benchmark framework with saved reports, regression modes, and run comparison

## Project Structure

```text
frontend/
backend/
database/
engine/
docs/
```

## Quick Start

1. Create the required virtual environment:

   ```bash
   python3 -m venv EAI
   source EAI/bin/activate
   ```

2. Install dependencies:

   ```bash
   pip install -r backend/requirements.txt
   pip install -r frontend/requirements.txt
   ```

3. Create runtime config:

   ```bash
   cp backend/.env.example backend/.env
   ```

4. Start the backend:

   ```bash
   uvicorn backend.main:app --reload
   ```

5. Start the frontend:

   ```bash
   streamlit run frontend/app.py
   ```

6. Open the frontend and connect a PostgreSQL database.

## Docker

Start the backend, frontend, and sample PostgreSQL service with:

```bash
docker compose up --build
```

The frontend will be available on `http://127.0.0.1:8501` and the backend on `http://127.0.0.1:8000`.

## API Docs

FastAPI interactive documentation is available at:

- `http://127.0.0.1:8000/docs`
- `http://127.0.0.1:8000/redoc`

## Production Layer

- `.env`-driven runtime configuration in [backend/.env.example](/Users/chakri/Documents/Enterprise AI Analytics Agent/backend/.env.example:1)
- Structured request and application logging with request ids
- Centralized HTTP, validation, and unhandled exception responses
- Dockerfiles for backend and frontend plus `docker-compose.yml`
- GitHub Actions test workflow in [.github/workflows/ci.yml](/Users/chakri/Documents/Enterprise AI Analytics Agent/.github/workflows/ci.yml:1)
- Optional MLflow tracking for question, workflow, analysis, root-cause, and benchmark runs

## Evaluation and Feedback

- Feedback is stored locally at `backend/data/feedback.jsonl`
- Benchmark reports are written to `backend/data/evaluation_reports`
- Corrected SQL feedback can become regression fixtures automatically
- Evaluation supports workflow filters, tag filters, failed-only regression mode, feedback-only regression mode, and saved run comparison

## Useful Endpoints

- `POST /connect-database`
- `POST /scan-schema`
- `POST /semantic-catalog`
- `POST /ask`
- `POST /analyze`
- `POST /root-cause`
- `POST /multi-agent`
- `POST /feedback`
- `POST /feedback-summary`
- `POST /run-evaluation`
- `GET /evaluation-cases`
- `GET /evaluation-reports`
- `GET /evaluation-compare`

## Architecture and Demo

- Architecture diagram: [docs/architecture.md](/Users/chakri/Documents/Enterprise AI Analytics Agent/docs/architecture.md:1)
- Local setup notes: [docs/setup.md](/Users/chakri/Documents/Enterprise AI Analytics Agent/docs/setup.md:1)
- Demo video outline: [docs/demo_video.md](/Users/chakri/Documents/Enterprise AI Analytics Agent/docs/demo_video.md:1)

## CI

Run the same checks locally that GitHub Actions runs:

```bash
python -m compileall backend frontend tests
python -m unittest discover -s tests
```
