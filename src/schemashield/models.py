"""Client for a chat-completions inference endpoint."""
from __future__ import annotations

import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .contracts import Model
from .errors import ModelError


def hosted_model(base_url: str, model_name: str, api_key: str | None) -> Model:
    """Adapt an OpenAI-compatible chat-completions endpoint."""
    def generate(system: str, prompt: str) -> str:
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        payload = {
            "model": model_name,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "temperature": 0,
            "max_tokens": 256,
        }
        request = Request(
            base_url.rstrip("/") + "/chat/completions",
            data=json.dumps(payload).encode(),
            headers=headers,
            method="POST",
        )
        try:
            with urlopen(request, timeout=60) as response:
                text = json.load(response)["choices"][0]["message"]["content"]
        except HTTPError as exc:
            raise ModelError(f"The model endpoint returned HTTP {exc.code}.") from exc
        except (URLError, TimeoutError) as exc:
            raise ModelError("Could not reach the model endpoint.") from exc
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ModelError("The model endpoint returned an unexpected response.") from exc
        if not isinstance(text, str):
            raise ModelError("The model endpoint returned no SQL.")
        return text

    return generate
