"""Azure Functions entry point (Python v2 programming model).

Routes (all under /api):
  GET  /ui                 web app (upload, history, ask by text or voice)
  GET  /health             configuration check
  POST /receipts           capture a receipt photo or PDF -> structured, categorised expense
  GET  /expenses           recent expenses
  GET  /expenses/{id}      one expense
  POST /ask                {"question": "..."} -> RAG answer with cited receipts
  GET  /speech/token       short-lived Azure AI Speech token for the browser
"""

import hmac
import json
import logging
from collections.abc import Callable
from functools import lru_cache, wraps
from pathlib import Path
from typing import Any

import azure.functions as func

from smartcapture import clients, search_index, speech
from smartcapture.config import ConfigError, Settings
from smartcapture.extraction import ExtractionError
from smartcapture.pipeline import SmartCapture

app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)
log = logging.getLogger("smartcapture")

WEB_DIR = Path(__file__).parent / "web"


@lru_cache(maxsize=1)
def settings() -> Settings:
    return Settings.from_env()


@lru_cache(maxsize=1)
def service() -> SmartCapture:
    s = settings()
    # Create the search index on first use so a fresh deployment works without a setup step.
    search_index.ensure_index(clients.search_index(s), s.search_index, s.embedding_dimensions)
    return SmartCapture.from_settings(s)


def json_response(body: Any, status: int = 200) -> func.HttpResponse:
    return func.HttpResponse(
        json.dumps(body, ensure_ascii=False, default=str), status_code=status, mimetype="application/json"
    )


def error(message: str, status: int) -> func.HttpResponse:
    return json_response({"error": message}, status)


def api(handler: Callable[[func.HttpRequest], func.HttpResponse]) -> Callable[[func.HttpRequest], func.HttpResponse]:
    """Access-code check and uniform error handling for API routes."""

    @wraps(handler)
    def wrapper(req: func.HttpRequest) -> func.HttpResponse:
        code = settings().access_code
        if code and not hmac.compare_digest(req.headers.get("x-access-code", ""), code):
            return error("Missing or wrong access code.", 401)
        try:
            return handler(req)
        except ExtractionError as e:
            return error(str(e), 422)
        except ValueError as e:
            return error(str(e), 400)
        except ConfigError as e:
            log.error("Configuration error: %s", e)
            return error(str(e), 503)
        except Exception:
            log.exception("Unhandled error in %s", handler.__name__)
            return error("Something went wrong. Check Application Insights for details.", 500)

    return wrapper


@app.route(route="ui", methods=["GET"])
def ui(req: func.HttpRequest) -> func.HttpResponse:
    return func.HttpResponse((WEB_DIR / "index.html").read_text(encoding="utf-8"), mimetype="text/html")


@app.route(route="health", methods=["GET"])
def health(req: func.HttpRequest) -> func.HttpResponse:
    s = settings()
    checks = {
        "document_intelligence": bool(s.docintel_endpoint),
        "openai": bool(s.openai_endpoint),
        "search": bool(s.search_endpoint),
        "speech": bool(s.speech_region and s.speech_key),
        "blob_storage": bool(s.receipts_connection or s.receipts_account_url),
    }
    return json_response({"status": "ok", "configured": checks, "access_code_required": bool(s.access_code)})


@app.route(route="receipts", methods=["POST"])
@api
def capture_receipt(req: func.HttpRequest) -> func.HttpResponse:
    upload = req.files.get("file") if req.files else None
    if upload is not None:
        data, content_type = upload.read(), upload.mimetype or upload.content_type
    else:
        data, content_type = req.get_body(), req.headers.get("content-type", "")
    expense = service().capture(data, content_type)
    return json_response(expense.to_dict(), 201)


@app.route(route="expenses", methods=["GET"])
@api
def list_expenses(req: func.HttpRequest) -> func.HttpResponse:
    try:
        top = min(max(int(req.params.get("top", "50")), 1), 200)
    except ValueError:
        raise ValueError("top must be a number") from None
    return json_response({"expenses": [e.to_dict() for e in service().list_expenses(top)]})


@app.route(route="expenses/{id}", methods=["GET"])
@api
def get_expense(req: func.HttpRequest) -> func.HttpResponse:
    expense = service().get_expense(req.route_params["id"])
    return json_response(expense.to_dict()) if expense else error("Expense not found.", 404)


@app.route(route="ask", methods=["POST"])
@api
def ask(req: func.HttpRequest) -> func.HttpResponse:
    try:
        body = req.get_json()
    except ValueError:
        raise ValueError('Send JSON like {"question": "..."}') from None
    return json_response(service().ask(str(body.get("question", ""))))


@app.route(route="speech/token", methods=["GET"])
@api
def speech_token(req: func.HttpRequest) -> func.HttpResponse:
    s = settings()
    s.require("speech_region", "speech_key")
    return json_response({"token": speech.issue_token(s.speech_region, s.speech_key), "region": s.speech_region})
