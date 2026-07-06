from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Enterprise Analytics Agent"
    app_env: str = "development"
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    log_level: str = "INFO"
    log_json: bool = True
    default_database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/ctr_sample"
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "llama3.1:8b"
    query_timeout_ms: int = 30000
    max_result_rows: int = 1000
    max_result_columns: int = 50
    default_page_size: int = 100
    max_page_size: int = 500
    query_cache_size: int = 25
    feedback_storage_path: str = "backend/data/feedback.jsonl"
    evaluation_cases_path: str = "engine/evaluation_questions.json"
    evaluation_reports_dir: str = "backend/data/evaluation_reports"
    mlflow_enabled: bool = False
    mlflow_tracking_uri: str = "file:./backend/data/mlruns"
    mlflow_experiment_name: str = "enterprise_analytics_agent"

    model_config = SettingsConfigDict(
        env_file="backend/.env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
