import json

import httpx


def test_local_model(base_url: str, model: str, prompt: str) -> tuple[bool, str]:
    endpoint = f"{base_url.rstrip('/')}/api/generate"
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
    }

    try:
        with httpx.Client(timeout=60.0) as client:
            response = client.post(endpoint, json=payload)
            response.raise_for_status()
        data = response.json()
        message = data.get("response", "").strip()
        if not message:
            return False, "Local model responded without content."
        return True, message
    except httpx.HTTPError as exc:
        return False, f"Local model request failed: {exc}"


def generate_local_model_response(base_url: str, model: str, prompt: str) -> tuple[bool, str]:
    endpoint = f"{base_url.rstrip('/')}/api/generate"
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "format": "json",
    }

    try:
        with httpx.Client(timeout=120.0) as client:
            response = client.post(endpoint, json=payload)
            response.raise_for_status()
        data = response.json()
        message = data.get("response", "").strip()
        if not message:
            return False, "Local model responded without content."
        return True, message
    except httpx.HTTPError as exc:
        return False, f"Local model request failed: {exc}"


def parse_json_response(response_text: str) -> tuple[bool, dict]:
    try:
        return True, json.loads(response_text)
    except json.JSONDecodeError as exc:
        return False, {"error": f"Model did not return valid JSON: {exc}"}
