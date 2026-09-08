import json

import azure.functions as func
import pytest

import function_app
from smartcapture.config import Settings
from smartcapture.extraction import ExtractionError
from smartcapture.models import Expense


class StubService:
    def __init__(self, error: Exception | None = None):
        self.error = error
        self.captured = None

    def capture(self, data, content_type):
        if self.error:
            raise self.error
        self.captured = (data, content_type)
        return Expense(merchant="Shop", total=1.0)


@pytest.fixture
def stub(monkeypatch):
    def install(service=None, settings=None):
        monkeypatch.setattr(function_app, "service", lambda: service or StubService())
        monkeypatch.setattr(function_app, "settings", lambda: settings or Settings())
        return service

    return install


def call(fn, req):
    # @app.route wraps the user function; get the underlying callable.
    user_fn = fn.build().get_user_function() if hasattr(fn, "build") else fn
    return user_fn(req)


def multipart(content: bytes, content_type: str) -> func.HttpRequest:
    body = (
        b'--B\r\nContent-Disposition: form-data; name="file"; filename="r.png"\r\n'
        + f"Content-Type: {content_type}\r\n\r\n".encode()
        + content
        + b"\r\n--B--\r\n"
    )
    return func.HttpRequest(
        "POST", "/api/receipts", headers={"Content-Type": "multipart/form-data; boundary=B"}, body=body
    )


def test_capture_accepts_multipart(stub):
    service = stub(StubService())
    resp = call(function_app.capture_receipt, multipart(b"IMG", "image/png"))
    assert resp.status_code == 201
    assert service.captured == (b"IMG", "image/png")
    assert json.loads(resp.get_body())["merchant"] == "Shop"


def test_capture_accepts_raw_body(stub):
    service = stub(StubService())
    req = func.HttpRequest("POST", "/api/receipts", headers={"Content-Type": "image/jpeg"}, body=b"JPG")
    assert call(function_app.capture_receipt, req).status_code == 201
    assert service.captured == (b"JPG", "image/jpeg")


@pytest.mark.parametrize(
    ("error", "status"), [(ExtractionError("no receipt"), 422), (ValueError("bad"), 400), (RuntimeError("x"), 500)]
)
def test_errors_map_to_status_codes(stub, error, status):
    stub(StubService(error))
    resp = call(function_app.capture_receipt, multipart(b"IMG", "image/png"))
    assert resp.status_code == status


def test_access_code_is_enforced(stub):
    stub(StubService(), Settings(access_code="s3cret"))
    req = multipart(b"IMG", "image/png")
    assert call(function_app.capture_receipt, req).status_code == 401
    ok = func.HttpRequest(
        "POST", "/api/receipts", headers={"Content-Type": "image/png", "x-access-code": "s3cret"}, body=b"I"
    )
    assert call(function_app.capture_receipt, ok).status_code == 201


def test_ui_is_served():
    resp = call(function_app.ui, func.HttpRequest("GET", "/api/ui", body=b""))
    assert resp.status_code == 200 and b"Smart Capture" in resp.get_body()
