from __future__ import annotations

from typing import Any

from backend.config import settings
from backend.services.logging_utils import get_logger

try:
    import mlflow
except ImportError:  # pragma: no cover - optional at runtime
    mlflow = None


logger = get_logger(__name__)


def track_workflow_event(
    *,
    run_name: str,
    params: dict[str, Any],
    metrics: dict[str, float],
    tags: dict[str, str],
) -> None:
    if not settings.mlflow_enabled or mlflow is None:
        return
    try:
        mlflow.set_tracking_uri(settings.mlflow_tracking_uri)
        mlflow.set_experiment(settings.mlflow_experiment_name)
        with mlflow.start_run(run_name=run_name):
            mlflow.log_params({key: value for key, value in params.items() if value not in (None, "")})
            mlflow.log_metrics(metrics)
            mlflow.set_tags(tags)
    except Exception as exc:  # pragma: no cover - best-effort tracking
        logger.warning(
            "mlflow_tracking_failed",
            extra={"event_name": "mlflow_tracking_failed", "details": {"error": str(exc), "run_name": run_name}},
        )
