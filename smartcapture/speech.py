"""Azure AI Speech helpers.

The browser does speech-to-text and text-to-speech with the Speech SDK for JavaScript. It never
sees the Speech key: it asks this backend for a short-lived (10 minute) authorization token.
"""

from __future__ import annotations

import requests


def issue_token(region: str, key: str, timeout: float = 10) -> str:
    response = requests.post(
        f"https://{region}.api.cognitive.microsoft.com/sts/v1.0/issueToken",
        headers={"Ocp-Apim-Subscription-Key": key, "Content-Length": "0"},
        timeout=timeout,
    )
    response.raise_for_status()
    return response.text
