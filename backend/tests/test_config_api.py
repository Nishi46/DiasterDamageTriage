from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import create_app

CONFIG_PATH = "/api/v1/config"


def client_with(settings: Settings) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


def test_config_returns_the_public_settings() -> None:
    response = client_with(Settings(_env_file=None, intake_passcode=None)).get(CONFIG_PATH)

    assert response.status_code == 200
    assert response.json() == {
        "town_name": "Pleasanton",
        "town_bbox": [-121.95, 37.61, -121.80, 37.71],
        "town_center": [-121.8747, 37.6624],
        "passcode_required": False,
        "voice_enabled": False,
        "good_accuracy_m": 100,
        "max_photo_bytes": 10_485_760,
        "max_text_length": 2000,
    }


def test_passcode_required_when_the_passcode_is_set() -> None:
    settings = Settings(
        _env_file=None,
        intake_passcode="very-secret-code",
        simulator_token="sim-secret-token-long-enough-for-32",
    )
    response = client_with(settings).get(CONFIG_PATH)

    assert response.status_code == 200
    assert response.json()["passcode_required"] is True
    assert "very-secret-code" not in response.text
    assert "sim-secret-token-long-enough-for-32" not in response.text


def test_config_needs_no_login() -> None:
    response = client_with(Settings(_env_file=None)).get(CONFIG_PATH)
    assert response.status_code == 200
