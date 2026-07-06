from __future__ import annotations

import csv
import json
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from threading import Lock
from typing import Any
from uuid import uuid4

from backend.config import settings


@dataclass
class FeedbackEntry:
    feedback_id: str
    created_at: str
    connection_id: str
    run_id: str
    workflow_type: str
    feedback_label: str
    question: str
    generated_sql: str
    final_answer: str
    user_note: str
    corrected_sql: str
    error_message: str
    prompt_version: str
    graph_version: str
    metadata: dict[str, Any]


class JsonlFeedbackStore:
    def __init__(self, path: str) -> None:
        self._path = Path(path)
        self._lock = Lock()

    def save_feedback(
        self,
        *,
        connection_id: str,
        run_id: str,
        workflow_type: str,
        feedback_label: str,
        question: str,
        generated_sql: str,
        final_answer: str,
        user_note: str = "",
        corrected_sql: str = "",
        error_message: str = "",
        prompt_version: str = "",
        graph_version: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> FeedbackEntry:
        entry = FeedbackEntry(
            feedback_id=str(uuid4()),
            created_at=datetime.now(timezone.utc).isoformat(),
            connection_id=connection_id,
            run_id=run_id,
            workflow_type=workflow_type,
            feedback_label=feedback_label,
            question=question,
            generated_sql=generated_sql,
            final_answer=final_answer,
            user_note=user_note,
            corrected_sql=corrected_sql,
            error_message=error_message,
            prompt_version=prompt_version,
            graph_version=graph_version,
            metadata=metadata or {},
        )
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            with self._path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry.__dict__, ensure_ascii=True) + "\n")
        return entry

    def list_feedback(
        self,
        *,
        workflow_type: str = "",
        feedback_label: str = "",
        limit: int = 100,
    ) -> list[FeedbackEntry]:
        if not self._path.exists():
            return []
        records: list[FeedbackEntry] = []
        with self._lock:
            with self._path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    payload = json.loads(line)
                    entry = FeedbackEntry(**payload)
                    if workflow_type and entry.workflow_type != workflow_type:
                        continue
                    if feedback_label and entry.feedback_label != feedback_label:
                        continue
                    records.append(entry)
        return records[-limit:][::-1]

    def latest_feedback_by_run(self, *, workflow_type: str = "") -> list[FeedbackEntry]:
        latest: dict[tuple[str, str], FeedbackEntry] = {}
        for entry in reversed(self.list_feedback(workflow_type=workflow_type, limit=10000)):
            latest[(entry.workflow_type, entry.run_id)] = entry
        return list(latest.values())

    def summarize_feedback(self, *, workflow_type: str = "") -> dict[str, Any]:
        records = self.list_feedback(workflow_type=workflow_type, limit=10000)
        latest_records = self.latest_feedback_by_run(workflow_type=workflow_type)
        label_counts = Counter(entry.feedback_label for entry in latest_records)
        workflow_counts = Counter(entry.workflow_type for entry in latest_records)
        helpful_total = label_counts.get("helpful", 0) + label_counts.get("not_helpful", 0)
        correctness_total = label_counts.get("correct", 0) + label_counts.get("incorrect", 0)
        correction_count = sum(1 for entry in records if entry.corrected_sql.strip())
        return {
            "total_feedback": len(records),
            "latest_feedback_entries": len(latest_records),
            "helpful_rate": round(label_counts.get("helpful", 0) / helpful_total, 4) if helpful_total else 0.0,
            "incorrect_rate": round(label_counts.get("incorrect", 0) / correctness_total, 4) if correctness_total else 0.0,
            "by_workflow": dict(sorted(workflow_counts.items())),
            "by_label": [{"label": label, "count": count} for label, count in sorted(label_counts.items())],
            "correction_count": correction_count,
        }

    def export_feedback(self, *, export_format: str, workflow_type: str = "") -> str:
        records = self.list_feedback(workflow_type=workflow_type, limit=10000)
        if export_format == "json":
            return json.dumps([entry.__dict__ for entry in records], indent=2)

        buffer = StringIO()
        writer = csv.DictWriter(
            buffer,
            fieldnames=[
                "feedback_id",
                "created_at",
                "connection_id",
                "run_id",
                "workflow_type",
                "feedback_label",
                "question",
                "generated_sql",
                "final_answer",
                "user_note",
                "corrected_sql",
                "error_message",
                "prompt_version",
                "graph_version",
                "metadata",
            ],
        )
        writer.writeheader()
        for entry in records:
            row = dict(entry.__dict__)
            row["metadata"] = json.dumps(row["metadata"], ensure_ascii=True)
            writer.writerow(row)
        return buffer.getvalue()

    def build_evaluation_fixtures(self) -> list[dict[str, Any]]:
        records = self.list_feedback(limit=10000)
        fixtures: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for entry in records:
            if not entry.corrected_sql.strip():
                continue
            key = (entry.workflow_type, entry.run_id)
            if key in seen:
                continue
            seen.add(key)
            fixtures.append(
                {
                    "name": f"{entry.workflow_type}_{entry.run_id}",
                    "workflow_type": entry.workflow_type,
                    "question": entry.question,
                    "expected_sql": entry.corrected_sql,
                    "generated_sql": entry.generated_sql,
                    "feedback_label": entry.feedback_label,
                    "note": entry.user_note,
                }
            )
        return fixtures


feedback_store = JsonlFeedbackStore(settings.feedback_storage_path)
