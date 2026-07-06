# Architecture

```mermaid
flowchart TD
    User["User"] --> Frontend["Streamlit Frontend"]
    Frontend --> API["FastAPI Backend"]
    API --> Conn["Connection Store"]
    API --> Catalog["Semantic Catalog"]
    API --> Prompt["Prompt Builder"]
    API --> Validator["SQL Validator"]
    API --> Engine["Execution Engine"]
    API --> Viz["Visualization Engine"]
    API --> Explain["Explanation Engine"]
    API --> Analytics["Analytics and Root Cause Workflows"]
    API --> Graph["Multi-Agent Workflow"]
    API --> Feedback["Feedback Store"]
    API --> Eval["Evaluation Harness"]
    API --> Track["Logging and MLflow Tracking"]
    Conn --> DB["PostgreSQL Database"]
    Prompt --> Ollama["Ollama Local Model"]
    Explain --> Ollama
    Graph --> Ollama
    Eval --> Feedback
```

## Request Flow

1. The frontend sends a database connection, question, analysis request, or evaluation request to the backend.
2. The backend loads connection context, scanned schema, and the semantic catalog.
3. For question workflows, the backend builds prompt context, calls the local model, validates SQL, executes it safely, and renders results, charts, and explanations.
4. For analysis and diagnosis workflows, the backend runs deterministic comparison logic and then produces business-facing summaries.
5. For workflow orchestration, the backend routes the request through the multi-agent graph with clarification, repair, execution, and reporting steps.
6. Feedback and benchmark results are stored locally for continuous improvement.

## Production Notes

- Configuration is driven by `backend/.env`.
- Structured request logging emits request id, path, method, status, and latency.
- Optional MLflow tracking records prompt, model, latency, and benchmark metrics when enabled.
- Docker and GitHub Actions provide repeatable local and CI execution paths.
