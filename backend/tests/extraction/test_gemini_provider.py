import json
import math
from pathlib import Path
from typing import Any

import httpx
import pytest
from google.genai import errors, types

from app.domain.enums import ExtractionErrorCode
from app.extraction.providers.base import (
    EmbeddingFailed,
    ModelAuthRejected,
    ModelRateLimited,
    ModelRequest,
    ModelRequestRejected,
    ModelSafetyBlocked,
    ModelUnavailable,
)
from app.extraction.providers.gemini import (
    GeminiEmbedder,
    GeminiVisionModel,
    http_options,
    map_api_error,
)
from app.extraction.schema import ExtractionOutput, provider_json_schema

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "gemini"
MODEL = "gemini-2.5-flash"


def _fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


def _api_error(name: str) -> errors.APIError:
    body = _fixture(name)
    code = body["error"]["code"]
    cls = errors.ClientError if code < 500 else errors.ServerError
    return cls(code, body)


class StubModels:
    """Stands in for `genai.Client().models`; records each call's arguments."""

    def __init__(self, *, generate: Any = None, embed: Any = None) -> None:
        self._generate = generate
        self._embed = embed
        self.generate_calls: list[dict[str, Any]] = []
        self.embed_calls: list[dict[str, Any]] = []

    def generate_content(
        self, *, model: str, contents: list[types.Content], config: types.GenerateContentConfig
    ) -> types.GenerateContentResponse:
        self.generate_calls.append({"model": model, "contents": contents, "config": config})
        if isinstance(self._generate, BaseException):
            raise self._generate
        return types.GenerateContentResponse.model_validate(self._generate)

    def embed_content(
        self, *, model: str, contents: str, config: types.EmbedContentConfig
    ) -> types.EmbedContentResponse:
        self.embed_calls.append({"model": model, "contents": contents, "config": config})
        if isinstance(self._embed, BaseException):
            raise self._embed
        return types.EmbedContentResponse.model_validate(self._embed)


def _request(photo: bytes | None = None) -> ModelRequest:
    return ModelRequest(
        system="You classify damage.",
        user="Report text: tree down",
        response_schema=provider_json_schema(),
        photo=photo,
        photo_mime_type="image/jpeg" if photo is not None else None,
    )


def test_provider_schema_is_accepted_by_the_sdk_schema_type() -> None:
    # types.Schema forbids unknown keys, so this proves every keyword is one Gemini knows.
    types.Schema.model_validate(provider_json_schema())


def test_recorded_success_parses_into_the_contract() -> None:
    stub = StubModels(generate=_fixture("generate_success.json"))
    model = GeminiVisionModel(stub, model=MODEL)

    reply = model.generate(_request())

    assert reply.model == MODEL
    assert ExtractionOutput.model_validate_json(reply.text).damage_type == "fallen_tree"


def test_request_carries_schema_system_prompt_and_photo() -> None:
    stub = StubModels(generate=_fixture("generate_success.json"))

    GeminiVisionModel(stub, model=MODEL).generate(_request(photo=b"\xff\xd8photo"))

    call = stub.generate_calls[0]
    config: types.GenerateContentConfig = call["config"]
    assert call["model"] == MODEL
    assert config.response_mime_type == "application/json"
    assert config.response_schema == types.Schema.model_validate(provider_json_schema())
    assert config.system_instruction == "You classify damage."
    parts = call["contents"][0].parts
    assert parts[0].text == "Report text: tree down"
    assert parts[1].inline_data.data == b"\xff\xd8photo"
    assert parts[1].inline_data.mime_type == "image/jpeg"


def test_text_only_request_sends_no_image_part() -> None:
    stub = StubModels(generate=_fixture("generate_success.json"))

    GeminiVisionModel(stub, model=MODEL).generate(_request())

    assert len(stub.generate_calls[0]["contents"][0].parts) == 1


def test_http_options_set_timeout_and_turn_sdk_retries_off() -> None:
    options = http_options(timeout_s=30)

    assert options.timeout == 30_000
    assert options.retry_options is not None
    assert options.retry_options.attempts == 1


def test_429_maps_to_rate_limited_with_retry_delay() -> None:
    mapped = map_api_error(_api_error("error_429.json"), model=MODEL)

    assert isinstance(mapped, ModelRateLimited)
    assert mapped.retry_after_s == 32
    assert mapped.model == MODEL


def test_resource_exhausted_without_429_code_is_rate_limited() -> None:
    body = {"error": {"code": 0, "message": "quota", "status": "RESOURCE_EXHAUSTED"}}

    mapped = map_api_error(errors.APIError(0, body), model=MODEL)

    assert isinstance(mapped, ModelRateLimited)
    assert mapped.retry_after_s is None


@pytest.mark.parametrize("name", ["error_500.json", "error_503.json"])
def test_server_errors_map_to_unavailable(name: str) -> None:
    assert isinstance(map_api_error(_api_error(name), model=MODEL), ModelUnavailable)


def test_other_client_errors_map_to_rejected() -> None:
    mapped = map_api_error(_api_error("error_400.json"), model=MODEL)

    assert isinstance(mapped, ModelRequestRejected)
    assert not isinstance(mapped, ModelAuthRejected)
    assert mapped.code is ExtractionErrorCode.MODEL_REQUEST_REJECTED


@pytest.mark.parametrize(
    "name", ["error_401.json", "error_403.json", "error_400_api_key_invalid.json"]
)
def test_a_rejected_key_maps_to_auth_rejected(name: str) -> None:
    # Gemini answers a wrong key with 400 API_KEY_INVALID, a blocked or leaked key with 403.
    mapped = map_api_error(_api_error(name), model=MODEL)

    assert isinstance(mapped, ModelAuthRejected)
    assert isinstance(mapped, ModelRequestRejected)  # never a reason to fall back
    assert mapped.code is ExtractionErrorCode.MODEL_AUTH_REJECTED


def test_embedding_with_a_rejected_key_fails_with_auth_rejected() -> None:
    stub = StubModels(embed=_api_error("error_403.json"))

    with pytest.raises(EmbeddingFailed) as caught:
        GeminiEmbedder(stub, model="gemini-embedding-001").embed("text")

    assert caught.value.code is ExtractionErrorCode.MODEL_AUTH_REJECTED


def test_generate_raises_the_mapped_error() -> None:
    stub = StubModels(generate=_api_error("error_429.json"))

    with pytest.raises(ModelRateLimited):
        GeminiVisionModel(stub, model=MODEL).generate(_request())


def test_timeout_maps_to_unavailable() -> None:
    stub = StubModels(generate=httpx.ReadTimeout("timed out"))

    with pytest.raises(ModelUnavailable, match="timed out"):
        GeminiVisionModel(stub, model=MODEL).generate(_request())


def test_connection_error_maps_to_unavailable() -> None:
    stub = StubModels(generate=httpx.ConnectError("refused"))

    with pytest.raises(ModelUnavailable):
        GeminiVisionModel(stub, model=MODEL).generate(_request())


@pytest.mark.parametrize("name", ["generate_safety_finish.json", "generate_prompt_blocked.json"])
def test_safety_block_maps_to_safety_blocked(name: str) -> None:
    stub = StubModels(generate=_fixture(name))

    with pytest.raises(ModelSafetyBlocked) as caught:
        GeminiVisionModel(stub, model=MODEL).generate(_request())

    assert caught.value.code is ExtractionErrorCode.SAFETY_BLOCKED


def test_embedding_is_768_long_and_normalised() -> None:
    stub = StubModels(embed=_fixture("embed_success.json"))
    embedder = GeminiEmbedder(stub, model="gemini-embedding-001")

    vector = embedder.embed("Large oak across Maple St")

    assert embedder.model_name == "gemini-embedding-001"
    assert len(vector) == 768
    assert math.isclose(math.sqrt(sum(v * v for v in vector)), 1.0, rel_tol=1e-9)
    config: types.EmbedContentConfig = stub.embed_calls[0]["config"]
    assert config.output_dimensionality == 768
    assert stub.embed_calls[0]["contents"] == "Large oak across Maple St"


def test_embedding_dimension_mismatch() -> None:
    stub = StubModels(embed=_fixture("embed_3072.json"))

    with pytest.raises(EmbeddingFailed) as caught:
        GeminiEmbedder(stub, model="gemini-embedding-001").embed("text")

    assert caught.value.code is ExtractionErrorCode.EMBEDDING_DIMENSION_MISMATCH


def test_embedding_api_error_maps_to_embedding_failed() -> None:
    stub = StubModels(embed=_api_error("error_503.json"))

    with pytest.raises(EmbeddingFailed) as caught:
        GeminiEmbedder(stub, model="gemini-embedding-001").embed("text")

    assert caught.value.code is ExtractionErrorCode.EMBEDDING_FAILED


def test_all_zero_embedding_is_rejected() -> None:
    stub = StubModels(embed={"embeddings": [{"values": [0.0] * 768}]})

    with pytest.raises(EmbeddingFailed):
        GeminiEmbedder(stub, model="gemini-embedding-001").embed("text")


def test_embedding_rate_limit_is_flagged_so_the_router_can_defer() -> None:
    stub = StubModels(embed=_api_error("error_429.json"))

    with pytest.raises(EmbeddingFailed) as caught:
        GeminiEmbedder(stub, model="gemini-embedding-001").embed("text")

    assert caught.value.rate_limited
    assert caught.value.code is ExtractionErrorCode.EMBEDDING_FAILED


def test_embedding_rate_limit_carries_geminis_retry_delay() -> None:
    stub = StubModels(embed=_api_error("error_429.json"))

    with pytest.raises(EmbeddingFailed) as caught:
        GeminiEmbedder(stub, model="gemini-embedding-001").embed("text")

    assert caught.value.retry_after_s == 32


def test_other_embedding_failures_are_not_rate_limits() -> None:
    stub = StubModels(embed=_api_error("error_503.json"))

    with pytest.raises(EmbeddingFailed) as caught:
        GeminiEmbedder(stub, model="gemini-embedding-001").embed("text")

    assert not caught.value.rate_limited
    assert caught.value.retry_after_s is None
