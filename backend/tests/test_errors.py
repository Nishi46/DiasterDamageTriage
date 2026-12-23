from http import HTTPStatus

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.errors import ApiError
from app.main import create_app

PROBE_PATH = "/api/v1/_test/probe"
FAILING_PATH = "/api/v1/_test/fail"


def _app_with_probe_routes() -> FastAPI:
    app = create_app()

    @app.get(PROBE_PATH)
    def probe(limit: int) -> dict[str, int]:
        return {"limit": limit}

    @app.get(FAILING_PATH)
    def fail() -> None:
        raise ApiError(
            code="REPORT_NOT_FOUND", message="No such report.", status=HTTPStatus.NOT_FOUND
        )

    return app


def _assert_error_shape(body: dict[str, object], status: int) -> dict[str, object]:
    assert set(body) == {"error"}
    error = body["error"]
    assert isinstance(error, dict)
    assert set(error) == {"code", "message", "status", "details"}
    assert isinstance(error["code"], str)
    assert error["code"] == error["code"].upper()
    assert isinstance(error["message"], str)
    assert error["message"]
    assert error["status"] == status
    assert isinstance(error["details"], list)
    return error


def test_unknown_route_returns_error_shape() -> None:
    client = TestClient(create_app())

    response = client.get("/api/v1/does-not-exist")

    assert response.status_code == HTTPStatus.NOT_FOUND
    error = _assert_error_shape(response.json(), HTTPStatus.NOT_FOUND)
    assert error["code"] == "NOT_FOUND"
    assert error["details"] == []


def test_wrong_method_returns_error_shape() -> None:
    client = TestClient(create_app())

    response = client.post("/api/v1/health")

    assert response.status_code == HTTPStatus.METHOD_NOT_ALLOWED
    error = _assert_error_shape(response.json(), HTTPStatus.METHOD_NOT_ALLOWED)
    assert error["code"] == "METHOD_NOT_ALLOWED"


def test_validation_error_returns_error_shape_with_field_details() -> None:
    client = TestClient(_app_with_probe_routes())

    response = client.get(PROBE_PATH, params={"limit": "not-a-number"})

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    error = _assert_error_shape(response.json(), HTTPStatus.UNPROCESSABLE_ENTITY)
    assert error["code"] == "VALIDATION_ERROR"
    details = error["details"]
    assert isinstance(details, list)
    assert len(details) == 1
    assert details[0]["field"] == "limit"
    assert details[0]["message"]


def test_missing_required_parameter_names_the_field() -> None:
    client = TestClient(_app_with_probe_routes())

    response = client.get(PROBE_PATH)

    error = _assert_error_shape(response.json(), HTTPStatus.UNPROCESSABLE_ENTITY)
    details = error["details"]
    assert isinstance(details, list)
    assert [detail["field"] for detail in details] == ["limit"]


def test_api_error_is_rendered_with_its_own_code_and_status() -> None:
    client = TestClient(_app_with_probe_routes())

    response = client.get(FAILING_PATH)

    assert response.status_code == HTTPStatus.NOT_FOUND
    error = _assert_error_shape(response.json(), HTTPStatus.NOT_FOUND)
    assert error["code"] == "REPORT_NOT_FOUND"
    assert error["message"] == "No such report."


def test_unhandled_exception_returns_internal_error_shape() -> None:
    app = create_app()

    @app.get("/api/v1/_test/boom")
    def boom() -> None:
        raise RuntimeError("secret internal detail")

    client = TestClient(app, raise_server_exceptions=False)

    response = client.get("/api/v1/_test/boom")

    assert response.status_code == HTTPStatus.INTERNAL_SERVER_ERROR
    error = _assert_error_shape(response.json(), HTTPStatus.INTERNAL_SERVER_ERROR)
    assert error["code"] == "INTERNAL_ERROR"
    assert "secret internal detail" not in str(error["message"])


def test_api_error_headers_are_copied_onto_the_response() -> None:
    app = create_app()

    @app.get("/api/v1/_test/limited")
    def limited() -> None:
        raise ApiError(
            code="RATE_LIMITED",
            message="Too many reports.",
            status=HTTPStatus.TOO_MANY_REQUESTS,
            headers={"Retry-After": "12"},
        )

    response = TestClient(app).get("/api/v1/_test/limited")

    assert response.status_code == 429
    assert response.headers["retry-after"] == "12"
    error = _assert_error_shape(response.json(), 429)
    assert error["code"] == "RATE_LIMITED"
