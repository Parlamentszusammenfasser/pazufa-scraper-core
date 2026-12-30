from __future__ import annotations

import asyncio
import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import litellm
import pytest
from litellm.llms.openrouter.chat.transformation import OpenrouterConfig
from pydantic import BaseModel, Field, ValidationInfo, model_validator

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from instructor.core import InstructorRetryException

from pazufa_corelib.llm.llm_connector import (
    TOKEN_ESTIMATE_OUTPUT_BUFFER,
    LLMAuthenticationError,
    LLMConnector,
    LLMConnectorError,
    LLMContextLengthError,
    LLMProviderError,
    LLMQuotaExceededError,
    LLMRateLimitError,
    LLMTemporaryProviderError,
    LLMValidationError,
    RateLimiter,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class Keywords(BaseModel):
    sachgebiete: list[str]
    schlagworte: list[str]


class SpeakerInfo(BaseModel):
    name: str
    party: str = Field(description="Party abbreviation")


def _make_connector(**kwargs: object) -> LLMConnector:
    defaults: dict[str, object] = {
        "model": "openai/gpt-4o-mini",
        "rate_limit_max_calls": None,
        "max_retries": 3,
    }
    defaults.update(kwargs)
    with patch("instructor.from_provider", return_value=MagicMock()):
        return LLMConnector(**defaults)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# extract() — input validation
# ---------------------------------------------------------------------------


class TestExtractInputValidation:
    """Verify that extract() rejects invalid inputs before calling the model."""

    def test_empty_prompt_raises(self) -> None:
        connector = _make_connector()
        with pytest.raises(ValueError, match="prompt must not be empty"):
            asyncio.run(connector.extract(prompt="   ", response_model=Keywords))

    def test_non_string_prompt_raises(self) -> None:
        connector = _make_connector()
        with pytest.raises(ValueError, match="prompt must be a string"):
            asyncio.run(connector.extract(prompt=42, response_model=Keywords))  # type: ignore[arg-type]

    def test_non_basemodel_response_model_raises(self) -> None:
        connector = _make_connector()
        with pytest.raises(
            ValueError, match="response_model must be a Pydantic BaseModel"
        ):
            asyncio.run(connector.extract(prompt="test", response_model=dict))  # type: ignore[arg-type,type-var]

    def test_string_response_model_raises(self) -> None:
        connector = _make_connector()
        with pytest.raises(
            ValueError, match="response_model must be a Pydantic BaseModel"
        ):
            asyncio.run(connector.extract(prompt="test", response_model="Keywords"))  # type: ignore[arg-type]

    def test_negative_validation_retries_raises(self) -> None:
        connector = _make_connector()
        with pytest.raises(
            ValueError, match="validation_retries must be a non-negative integer"
        ):
            asyncio.run(
                connector.extract(
                    prompt="test", response_model=Keywords, validation_retries=-1
                )
            )

    def test_bool_validation_retries_raises(self) -> None:
        connector = _make_connector()
        with pytest.raises(
            ValueError, match="validation_retries must be a non-negative integer"
        ):
            asyncio.run(
                connector.extract(
                    prompt="test",
                    response_model=Keywords,
                    validation_retries=True,  # type: ignore[arg-type]
                )
            )

    def test_non_string_system_prompt_raises(self) -> None:
        connector = _make_connector()
        with pytest.raises(ValueError, match="system_prompt must be a string or None"):
            asyncio.run(
                connector.extract(
                    prompt="test",
                    response_model=Keywords,
                    system_prompt=123,  # type: ignore[arg-type]
                )
            )


# ---------------------------------------------------------------------------
# extract() — happy path
# ---------------------------------------------------------------------------


class TestExtractHappyPath:
    """Verify extract() returns a validated Pydantic model on success."""

    @pytest.mark.asyncio
    async def test_returns_validated_model(self) -> None:
        connector = _make_connector()
        expected = Keywords(sachgebiete=["Bildung"], schlagworte=["Schule", "Lehrer"])

        mock_client = MagicMock()
        mock_client.chat.completions.create = AsyncMock(return_value=expected)
        connector._instructor_client = mock_client

        result = await connector.extract(
            prompt="Extrahiere Schlagworte",
            response_model=Keywords,
        )

        assert isinstance(result, Keywords)
        assert result.sachgebiete == ["Bildung"]
        assert result.schlagworte == ["Schule", "Lehrer"]

    @pytest.mark.asyncio
    async def test_passes_correct_kwargs_to_instructor(self) -> None:
        connector = _make_connector(temperature=0.1)
        expected = Keywords(sachgebiete=[], schlagworte=[])

        mock_client = MagicMock()
        mock_create = AsyncMock(return_value=expected)
        mock_client.chat.completions.create = mock_create
        connector._instructor_client = mock_client

        await connector.extract(
            prompt="test prompt",
            response_model=Keywords,
            system_prompt="Be precise.",
            validation_retries=3,
        )

        call_kwargs = mock_create.call_args[1]
        assert call_kwargs["model"] == "openai/gpt-4o-mini"
        assert call_kwargs["response_model"] is Keywords
        assert call_kwargs["max_retries"] == 3
        assert call_kwargs["temperature"] == 0.1
        # System prompt should be first message
        assert call_kwargs["messages"][0] == {
            "role": "system",
            "content": "Be precise.",
        }
        assert call_kwargs["messages"][1] == {"role": "user", "content": "test prompt"}

    @pytest.mark.asyncio
    async def test_no_system_prompt(self) -> None:
        connector = _make_connector()
        expected = Keywords(sachgebiete=[], schlagworte=[])

        mock_client = MagicMock()
        mock_create = AsyncMock(return_value=expected)
        mock_client.chat.completions.create = mock_create
        connector._instructor_client = mock_client

        await connector.extract(
            prompt="test prompt",
            response_model=Keywords,
            system_prompt=None,
        )

        call_kwargs = mock_create.call_args[1]
        assert len(call_kwargs["messages"]) == 1
        assert call_kwargs["messages"][0]["role"] == "user"

    @pytest.mark.asyncio
    async def test_zero_validation_retries(self) -> None:
        connector = _make_connector()
        expected = Keywords(sachgebiete=[], schlagworte=[])

        mock_client = MagicMock()
        mock_create = AsyncMock(return_value=expected)
        mock_client.chat.completions.create = mock_create
        connector._instructor_client = mock_client

        await connector.extract(
            prompt="test", response_model=Keywords, validation_retries=0
        )

        assert mock_create.call_args[1]["max_retries"] == 0


# ---------------------------------------------------------------------------
# extract() — token usage
# ---------------------------------------------------------------------------


_VALID = json.dumps({"sachgebiete": [], "schlagworte": []})
_INVALID = "{}"  # misses both fields, so Instructor re-prompts


def _response(
    arguments: str,
    prompt: int = 0,
    completion: int = 0,
    reasoning: int = 0,
    cost: float | None = None,
) -> litellm.ModelResponse:
    """An OpenRouter answer with *arguments* for Keywords, as litellm parses it.

    The JSON body goes through litellm's own OpenRouter transform, so the cost
    reaches the connector the way litellm hands it over: if litellm changes how
    it passes on ``usage.cost``, the cost tests fail.
    """
    usage: dict[str, object] = {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": prompt + completion,
        "completion_tokens_details": {"reasoning_tokens": reasoning},
    }
    if cost is not None:
        usage["cost"] = cost
    body = {
        "id": "gen",
        "object": "chat.completion",
        "created": 0,
        "model": "openai/gpt-4o-mini",
        "choices": [
            {
                "index": 0,
                "finish_reason": "tool_calls",
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call",
                            "type": "function",
                            "function": {"name": "Keywords", "arguments": arguments},
                        }
                    ],
                },
            }
        ],
        "usage": usage,
    }
    url = "https://openrouter.ai/api/v1/chat/completions"
    return OpenrouterConfig().transform_response(
        model="openai/gpt-4o-mini",
        raw_response=httpx.Response(200, json=body, request=httpx.Request("POST", url)),
        model_response=litellm.ModelResponse(),
        logging_obj=MagicMock(),
        request_data={},
        messages=[],
        optional_params={},
        litellm_params={},
        encoding=None,
    )


def _connector_answering(*responses: litellm.ModelResponse) -> LLMConnector:
    """A connector whose real Instructor client gets *responses* from litellm."""
    with patch("litellm.acompletion", AsyncMock(side_effect=list(responses))):
        return _make_connector()


class TestExtractThroughInstructor:
    """What extract() promises, checked through the real Instructor client."""

    @pytest.mark.asyncio
    async def test_validators_get_the_validation_context(self) -> None:
        contexts: list[object] = []

        class CheckedKeywords(Keywords):
            @model_validator(mode="after")
            def remember_context(self, info: ValidationInfo) -> CheckedKeywords:
                contexts.append(info.context)
                return self

        connector = _connector_answering(_response(_VALID, 1, 1))
        await connector.extract(
            prompt="a",
            response_model=CheckedKeywords,
            validation_context={"max_line": 3},
        )

        assert contexts == [{"max_line": 3}]

    @pytest.mark.asyncio
    @pytest.mark.parametrize("retries", [0, 1, 2])
    async def test_validation_retries_come_after_the_first_call(
        self, retries: int
    ) -> None:
        connector = _connector_answering(
            *[_response(_INVALID, 1, 1) for _ in range(retries + 2)]
        )

        with pytest.raises(LLMValidationError):
            await connector.extract(
                prompt="a", response_model=Keywords, validation_retries=retries
            )

        assert connector.prompt_tokens == retries + 1  # one token per call

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "text",
        ["a {{ b }} c", "a {% b %} c", "a {# b #} c", "{{{ a", "{% endraw %}{{ x }}"],
    )
    async def test_template_syntax_in_the_text_reaches_the_model_unchanged(
        self, text: str
    ) -> None:
        acompletion = AsyncMock(
            side_effect=[_response(_INVALID, 1, 1), _response(_VALID, 1, 1)]
        )
        with patch("litellm.acompletion", acompletion):
            connector = _make_connector()

        await connector.extract(
            prompt=text,
            system_prompt=text,
            response_model=Keywords,
            validation_context={"max_line": 3},
        )

        assert acompletion.call_count == 2  # the re-prompt is not rendered either
        for call in acompletion.call_args_list:
            sent = [m["content"] for m in call.kwargs["messages"][:2]]
            assert sent == [text, text]


_QUOTA_BODY = {
    "error": {
        "message": "You exceeded your current quota.",
        "type": "insufficient_quota",
        "code": "credit_balance_exhausted",
    }
}
_NO_CREDIT_BODY = {"error": {"message": "Insufficient credits.", "code": 402}}
_IN_FLIGHT_BODY = {
    "error": {
        "message": "This request would exceed your available credits.",
        "code": 402,
        "metadata": {"reason": "in_flight_budget_exhausted"},
    }
}
_RATE_LIMIT_BODY = {
    "error": {
        "message": "Rate limit reached.",
        "type": "requests",
        "code": "rate_limit_exceeded",
    }
}
_CONTEXT_BODY_OPENAI = {
    "error": {
        "message": "This model's maximum context length is 128000 tokens.",
        "type": "invalid_request_error",
        "code": "context_length_exceeded",
    }
}
_CONTEXT_BODY_OPENROUTER = {
    "error": {
        "message": "Provider returned error",
        "code": 400,
        "metadata": {
            "raw": json.dumps(
                {
                    "message": "Prompt 290679 > 262144 maximum context length",
                    "type": "invalid_request_prompt_too_long",
                }
            ),
            "provider_name": "Mistral",
        },
    }
}
_BAD_REQUEST_BODY = {
    "error": {"message": "Unknown parameter foo", "type": "invalid_request_error"}
}
_OPENAI = "openai/gpt-4o-mini"
_OPENROUTER = "openrouter/mistralai/mistral-medium-3-5"


@pytest.fixture
def provider_answering(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Callable[[int, object], list[int]]]:
    """A local provider, so that litellm itself builds the exceptions."""
    answer: list[tuple[int, bytes]] = []
    sent: list[int] = []  # the status of every response

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.rfile.read(int(self.headers["Content-Length"]))
            status, body = answer[-1]
            sent.append(status)
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    monkeypatch.setattr(litellm, "api_base", f"http://127.0.0.1:{server.server_port}")

    def set_answer(status: int, body: object) -> list[int]:
        answer.append((status, json.dumps(body).encode()))
        return sent

    yield set_answer
    server.shutdown()
    server.server_close()


class TestProviderErrorsThroughLitellm:
    """Which connector error a provider's error response ends up as."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("model", "status", "body", "expected", "message"),
        [
            (_OPENAI, 429, _QUOTA_BODY, LLMQuotaExceededError, "your current quota"),
            (_OPENROUTER, 429, _QUOTA_BODY, LLMQuotaExceededError, "current quota"),
            (_OPENROUTER, 402, _NO_CREDIT_BODY, LLMQuotaExceededError, "Insufficient"),
            (_OPENROUTER, 402, _IN_FLIGHT_BODY, LLMRateLimitError, "in-flight"),
            (_OPENROUTER, 429, _RATE_LIMIT_BODY, LLMRateLimitError, "rate limit"),
            (_OPENAI, 400, _CONTEXT_BODY_OPENAI, LLMContextLengthError, "128000"),
            (
                _OPENROUTER,
                400,
                _CONTEXT_BODY_OPENROUTER,
                LLMContextLengthError,
                "290679 > 262144",
            ),
            (_OPENROUTER, 400, _BAD_REQUEST_BODY, LLMProviderError, "request failed"),
        ],
    )
    async def test_error_type_and_message(
        self,
        provider_answering: Callable[[int, object], list[int]],
        model: str,
        status: int,
        body: object,
        expected: type[LLMProviderError],
        message: str,
    ) -> None:
        provider_answering(status, body)
        connector = LLMConnector(model=model, api_key="test", max_retries=0)

        with pytest.raises(LLMProviderError, match=message) as exc_info:
            await connector.extract(prompt="a", response_model=Keywords)

        assert type(exc_info.value) is expected

    @pytest.mark.asyncio
    @pytest.mark.parametrize("model", [_OPENAI, _OPENROUTER])
    async def test_exhausted_quota_is_not_retried(
        self, provider_answering: Callable[[int, object], list[int]], model: str
    ) -> None:
        sent = provider_answering(429, _QUOTA_BODY)
        connector = LLMConnector(model=model, api_key="test", max_retries=3)

        with pytest.raises(LLMQuotaExceededError):
            await connector.extract(prompt="a", response_model=Keywords)

        assert sent == [429]

    @pytest.mark.asyncio
    async def test_the_original_error_is_logged_as_a_warning(
        self,
        provider_answering: Callable[[int, object], list[int]],
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        provider_answering(400, _BAD_REQUEST_BODY)
        connector = LLMConnector(model=_OPENROUTER, api_key="test", max_retries=0)

        with (
            caplog.at_level(logging.WARNING, logger="pazufa_corelib.llm.llm_connector"),
            pytest.raises(LLMProviderError),
        ):
            await connector.extract(prompt="a", response_model=Keywords)

        assert "Unknown parameter foo" in caplog.text


class TestExtractUsage:
    """extract() sums tokens and reported cost of every provider response."""

    def test_starts_empty(self) -> None:
        connector = _make_connector()

        assert connector.prompt_tokens == 0
        assert connector.completion_tokens == 0
        assert connector.reasoning_tokens == 0
        assert connector.cost_usd is None  # not reported is not free

    @pytest.mark.asyncio
    async def test_accumulates_across_calls(self) -> None:
        connector = _connector_answering(
            _response(_VALID, 100, 20, reasoning=8, cost=0.25),
            _response(_VALID, 50, 5, cost=0.25),
        )

        await connector.extract(prompt="a", response_model=Keywords)
        await connector.extract(prompt="b", response_model=Keywords)

        assert connector.prompt_tokens == 150
        assert connector.completion_tokens == 25
        # Reasoning is part of completion, not extra.
        assert connector.reasoning_tokens == 8
        assert connector.cost_usd == 0.5

    @pytest.mark.asyncio
    async def test_counts_validation_retries(self) -> None:
        connector = _connector_answering(
            _response(_INVALID, 100, 10, cost=0.25),
            _response(_VALID, 100, 20, cost=0.25),
        )

        await connector.extract(prompt="a", response_model=Keywords)

        assert connector.prompt_tokens == 200
        assert connector.completion_tokens == 30
        assert connector.cost_usd == 0.5

    @pytest.mark.asyncio
    async def test_counts_failed_extraction(self) -> None:
        connector = _connector_answering(
            _response(_INVALID, 100, 10, cost=0.25),
            _response(_INVALID, 100, 10, cost=0.25),
        )

        # Which error it raises doesn't matter here, only that both responses count.
        with pytest.raises(LLMConnectorError):
            await connector.extract(prompt="a", response_model=Keywords)

        assert connector.prompt_tokens == 200
        assert connector.completion_tokens == 20
        assert connector.cost_usd == 0.5

    @pytest.mark.asyncio
    async def test_unreported_cost_stays_none(self) -> None:
        connector = _connector_answering(_response(_VALID, 10, 1))

        await connector.extract(prompt="a", response_model=Keywords)

        assert connector.prompt_tokens == 10
        assert connector.cost_usd is None


# ---------------------------------------------------------------------------
# extract() — validation failure → LLMValidationError
# ---------------------------------------------------------------------------


class TestExtractValidationFailure:
    """Verify Instructor validation failures map to LLMValidationError."""

    @pytest.mark.asyncio
    async def test_instructor_retry_exception_raises_validation_error(self) -> None:
        from instructor.core import InstructorRetryException

        connector = _make_connector()

        mock_client = MagicMock()
        mock_client.chat.completions.create = AsyncMock(
            side_effect=InstructorRetryException(
                n_attempts=3,
                messages=[],
                last_completion=None,
                total_usage=MagicMock(),
            )
        )
        connector._instructor_client = mock_client

        with pytest.raises(
            LLMValidationError, match="could not produce valid Keywords"
        ):
            await connector.extract(prompt="test", response_model=Keywords)

    @pytest.mark.asyncio
    async def test_real_instructor_validation_failure(self) -> None:
        # Instructor chains tenacity's RetryError as __cause__; it was read as a
        # provider error, so this raised LLMProviderError.
        connector = _connector_answering(_response(_INVALID), _response(_INVALID))

        with pytest.raises(LLMValidationError):
            await connector.extract(prompt="test", response_model=Keywords)


# ---------------------------------------------------------------------------
# extract() — network retry behaviour
# ---------------------------------------------------------------------------


class TestExtractNetworkRetry:
    """Verify network-level retries work correctly for extract()."""

    @pytest.mark.asyncio
    async def test_retries_on_timeout_then_succeeds(self) -> None:
        connector = _make_connector(max_retries=2)
        expected = Keywords(sachgebiete=["Justiz"], schlagworte=["Urteil"])

        mock_client = MagicMock()
        mock_client.chat.completions.create = AsyncMock(
            side_effect=[
                litellm.exceptions.Timeout(
                    message="timeout", model="test", llm_provider="openai"
                ),
                expected,
            ]
        )
        connector._instructor_client = mock_client

        with patch(
            "pazufa_corelib.llm.llm_connector.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            result = await connector.extract(prompt="test", response_model=Keywords)

        assert result.sachgebiete == ["Justiz"]
        assert mock_client.chat.completions.create.call_count == 2

    @pytest.mark.asyncio
    async def test_no_retry_on_auth_error(self) -> None:
        connector = _make_connector(max_retries=3)

        mock_client = MagicMock()
        mock_client.chat.completions.create = AsyncMock(
            side_effect=litellm.AuthenticationError(
                message="Invalid API key",
                llm_provider="openai",
                model="gpt-4o-mini",
                response=MagicMock(status_code=401),
            )
        )
        connector._instructor_client = mock_client

        with pytest.raises(LLMAuthenticationError):
            await connector.extract(prompt="test", response_model=Keywords)

        assert mock_client.chat.completions.create.call_count == 1

    @pytest.mark.asyncio
    async def test_exhausted_retries_raises(self) -> None:
        connector = _make_connector(max_retries=1)

        mock_client = MagicMock()
        mock_client.chat.completions.create = AsyncMock(
            side_effect=litellm.exceptions.Timeout(
                message="timeout", model="test", llm_provider="openai"
            )
        )
        connector._instructor_client = mock_client

        with patch(
            "pazufa_corelib.llm.llm_connector.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            with pytest.raises(LLMTemporaryProviderError):
                await connector.extract(prompt="test", response_model=Keywords)

        assert mock_client.chat.completions.create.call_count == 2


# ---------------------------------------------------------------------------
# extract() — Instructor client init
# ---------------------------------------------------------------------------


class TestExtractInstructorInit:
    """Verify the Instructor client is initialized during __init__."""

    def test_instructor_client_set_after_init(self) -> None:
        connector = _make_connector()
        assert connector._instructor_client is not None


# ---------------------------------------------------------------------------
# summarize() — public API
# ---------------------------------------------------------------------------


from pazufa_corelib.llm.models import ZusammenfassungResult  # noqa: E402


class TestSummarize:
    """Verify summarize() delegates to extract(ZusammenfassungResult) correctly."""

    @pytest.mark.asyncio
    async def test_returns_zusammenfassung_string(self) -> None:
        connector = _make_connector()
        expected = (
            "Eine prägnante Zusammenfassung des Textes über die geplante "
            "Bildungsreform und ihre wesentlichen Maßnahmen."
        )

        with patch.object(
            connector,
            "extract",
            new_callable=AsyncMock,
            return_value=ZusammenfassungResult(zusammenfassung=expected),
        ):
            result = await connector.summarize(
                "Langer Quellentext über Bildungspolitik."
            )

        assert result == expected

    @pytest.mark.asyncio
    async def test_empty_text_raises(self) -> None:
        connector = _make_connector()
        with pytest.raises(ValueError, match="text must not be empty"):
            await connector.summarize("   ")

    @pytest.mark.asyncio
    async def test_extract_called_with_zusammenfassung_model(self) -> None:
        connector = _make_connector()
        mock_extract = AsyncMock(
            return_value=ZusammenfassungResult(
                zusammenfassung=(
                    "Eine gültige Zusammenfassung des Quelltextes für den Test."
                )
            )
        )

        with patch.object(connector, "extract", mock_extract):
            await connector.summarize("Quellentext.")

        call_args = mock_extract.call_args
        assert call_args[0][1] is ZusammenfassungResult

    @pytest.mark.asyncio
    async def test_invalid_language_falls_back_to_deutsch(self) -> None:
        connector = _make_connector()
        captured: list[str] = []

        async def capture(
            prompt: str, response_model: type, **kwargs: object
        ) -> ZusammenfassungResult:
            captured.append(prompt)
            return ZusammenfassungResult(
                zusammenfassung="Eine gültige Zusammenfassung des Quelltextes für den Test."
            )

        with patch.object(connector, "extract", side_effect=capture):
            await connector.summarize("Quellentext.", language="   ")

        assert "Deutsch" in captured[0]

    @pytest.mark.asyncio
    async def test_length_limit_relaxes_minimum_via_context(self) -> None:
        """An explicit count limit forwards allow_short to the validator."""
        connector = _make_connector()
        mock_extract = AsyncMock(
            return_value=ZusammenfassungResult(
                zusammenfassung=(
                    "Eine gültige Zusammenfassung des Quelltextes für den Test."
                )
            )
        )

        with patch.object(connector, "extract", mock_extract):
            await connector.summarize("Quellentext.", word_count=5)

        assert mock_extract.call_args.kwargs["validation_context"] == {
            "allow_short": True
        }

    @pytest.mark.asyncio
    async def test_no_length_limit_keeps_floor(self) -> None:
        """Without a count limit no allow_short context is sent (floor applies)."""
        connector = _make_connector()
        mock_extract = AsyncMock(
            return_value=ZusammenfassungResult(
                zusammenfassung=(
                    "Eine gültige Zusammenfassung des Quelltextes für den Test."
                )
            )
        )

        with patch.object(connector, "extract", mock_extract):
            await connector.summarize("Quellentext.")

        assert mock_extract.call_args.kwargs["validation_context"] is None

    @pytest.mark.asyncio
    async def test_validation_error_propagates(self) -> None:
        connector = _make_connector()

        with patch.object(
            connector,
            "extract",
            new_callable=AsyncMock,
            side_effect=LLMValidationError(
                "could not produce valid ZusammenfassungResult"
            ),
        ):
            with pytest.raises(LLMValidationError):
                await connector.summarize("Quellentext.")

    @pytest.mark.asyncio
    async def test_provider_error_propagates(self) -> None:
        connector = _make_connector()

        with patch.object(
            connector,
            "extract",
            new_callable=AsyncMock,
            side_effect=LLMRateLimitError("rate limited"),
        ):
            with pytest.raises(LLMRateLimitError):
                await connector.summarize("Quellentext.")


# ---------------------------------------------------------------------------
# RateLimiter — basic behaviour
# ---------------------------------------------------------------------------


class TestRateLimiterBasic:
    """Verify basic RateLimiter request-count and construction behaviour."""

    def test_invalid_max_calls_raises(self) -> None:
        with pytest.raises(ValueError, match="max_calls must be an integer"):
            RateLimiter(max_calls="5", per_seconds=1.0)  # type: ignore[arg-type]

    def test_zero_max_calls_raises(self) -> None:
        with pytest.raises(ValueError, match="max_calls must be greater than 0"):
            RateLimiter(max_calls=0, per_seconds=1.0)

    def test_invalid_per_seconds_raises(self) -> None:
        with pytest.raises(ValueError, match="per_seconds must be a number"):
            RateLimiter(max_calls=5, per_seconds="abc")  # type: ignore[arg-type]

    def test_zero_per_seconds_raises(self) -> None:
        with pytest.raises(ValueError, match="per_seconds must be greater than 0"):
            RateLimiter(max_calls=5, per_seconds=0)

    def test_bool_max_calls_raises(self) -> None:
        with pytest.raises(ValueError, match="max_calls must be an integer"):
            RateLimiter(max_calls=True, per_seconds=1.0)

    @pytest.mark.asyncio
    async def test_grants_slots_up_to_max_calls(self) -> None:
        limiter = RateLimiter(max_calls=3, per_seconds=60.0)
        for _ in range(3):
            await limiter.acquire_slot()
        assert len(limiter._timestamps) == 3

    @pytest.mark.asyncio
    async def test_no_token_tracking_by_default(self) -> None:
        limiter = RateLimiter(max_calls=5, per_seconds=60.0)
        await limiter.acquire_slot(estimated_tokens=1000)
        # Token usage deque should remain empty when max_tokens is None
        assert len(limiter._token_usage) == 0


# ---------------------------------------------------------------------------
# RateLimiter — token budget (TPM)
# ---------------------------------------------------------------------------


class TestRateLimiterTokenBudget:
    """Verify token-based (TPM) rate limiting."""

    def test_invalid_max_tokens_raises(self) -> None:
        with pytest.raises(ValueError, match="max_tokens must be an integer"):
            RateLimiter(max_calls=5, per_seconds=1.0, max_tokens="1000")  # type: ignore[arg-type]

    def test_zero_max_tokens_raises(self) -> None:
        with pytest.raises(ValueError, match="max_tokens must be greater than 0"):
            RateLimiter(max_calls=5, per_seconds=1.0, max_tokens=0)

    def test_bool_max_tokens_raises(self) -> None:
        with pytest.raises(ValueError, match="max_tokens must be an integer"):
            RateLimiter(max_calls=5, per_seconds=1.0, max_tokens=True)

    def test_negative_max_tokens_raises(self) -> None:
        with pytest.raises(ValueError, match="max_tokens must be greater than 0"):
            RateLimiter(max_calls=5, per_seconds=1.0, max_tokens=-100)

    @pytest.mark.asyncio
    async def test_grants_slot_within_token_budget(self) -> None:
        limiter = RateLimiter(max_calls=10, per_seconds=60.0, max_tokens=30_000)
        await limiter.acquire_slot(estimated_tokens=10_000)
        assert len(limiter._token_usage) == 1
        assert limiter._token_usage[0][1] == 10_000

    @pytest.mark.asyncio
    async def test_tracks_cumulative_token_usage(self) -> None:
        limiter = RateLimiter(max_calls=10, per_seconds=60.0, max_tokens=30_000)
        await limiter.acquire_slot(estimated_tokens=10_000)
        await limiter.acquire_slot(estimated_tokens=15_000)
        assert len(limiter._token_usage) == 2

    @pytest.mark.asyncio
    async def test_blocks_when_token_budget_exceeded(self) -> None:
        """Second request should block when it would exceed the token budget."""
        limiter = RateLimiter(max_calls=10, per_seconds=60.0, max_tokens=30_000)
        await limiter.acquire_slot(estimated_tokens=25_000)

        # The next 25k request would push total to 50k > 30k, so it should wait.
        # We patch asyncio.sleep to avoid actually sleeping and verify it blocks.
        sleep_called = False
        original_sleep = asyncio.sleep

        async def mock_sleep(delay: float) -> None:
            nonlocal sleep_called
            sleep_called = True
            # Simulate time passing by expiring the old token entry.
            limiter._token_usage.clear()
            limiter._timestamps.clear()
            await original_sleep(0)

        with patch("asyncio.sleep", side_effect=mock_sleep):
            await limiter.acquire_slot(estimated_tokens=25_000)

        assert sleep_called

    @pytest.mark.asyncio
    async def test_zero_tokens_ignored_for_tracking(self) -> None:
        """Calls with estimated_tokens=0 should not create token usage entries."""
        limiter = RateLimiter(max_calls=10, per_seconds=60.0, max_tokens=30_000)
        await limiter.acquire_slot(estimated_tokens=0)
        assert len(limiter._token_usage) == 0

    @pytest.mark.asyncio
    async def test_none_max_tokens_ignores_token_estimates(self) -> None:
        """When max_tokens is None, estimated_tokens should be ignored entirely."""
        limiter = RateLimiter(max_calls=10, per_seconds=60.0, max_tokens=None)
        await limiter.acquire_slot(estimated_tokens=999_999)
        assert len(limiter._token_usage) == 0

    @pytest.mark.asyncio
    async def test_blocks_on_tokens_while_call_slots_available(self) -> None:
        """Token budget should block even when plenty of call slots remain."""
        limiter = RateLimiter(max_calls=100, per_seconds=60.0, max_tokens=10_000)
        # Use most of the token budget but only 1 of 100 call slots.
        await limiter.acquire_slot(estimated_tokens=9_000)
        assert len(limiter._timestamps) == 1  # plenty of call slots left

        sleep_called = False
        original_sleep = asyncio.sleep

        async def mock_sleep(delay: float) -> None:
            nonlocal sleep_called
            sleep_called = True
            # Simulate window expiry for tokens only.
            limiter._token_usage.clear()
            await original_sleep(0)

        with patch("asyncio.sleep", side_effect=mock_sleep):
            await limiter.acquire_slot(estimated_tokens=5_000)

        assert sleep_called, "Should have blocked on token budget, not call slots"


# ---------------------------------------------------------------------------
# LLMConnector — TPM configuration
# ---------------------------------------------------------------------------


class TestConnectorTPMConfig:
    """Verify LLMConnector passes TPM configuration to RateLimiter."""

    def test_max_tokens_passed_to_rate_limiter(self) -> None:
        connector = _make_connector(
            rate_limit_max_calls=10,
            rate_limit_max_tokens=30_000,
        )
        assert connector._rate_limiter is not None
        assert connector._rate_limiter.max_tokens == 30_000

    def test_max_tokens_none_by_default(self) -> None:
        connector = _make_connector(rate_limit_max_calls=10)
        assert connector._rate_limiter is not None
        assert connector._rate_limiter.max_tokens is None

    def test_invalid_max_tokens_disables_limiter(self) -> None:
        connector = _make_connector(
            rate_limit_max_calls=10,
            rate_limit_max_tokens=-5,
        )
        # Invalid max_tokens causes limiter init to fail gracefully
        assert connector._rate_limiter is None


# ---------------------------------------------------------------------------
# LLMConnector — token estimation
# ---------------------------------------------------------------------------


class TestEstimateRequestTokens:
    """Verify _estimate_request_tokens returns input tokens + output buffer."""

    def test_returns_zero_when_token_limiting_disabled(self) -> None:
        connector = _make_connector(rate_limit_max_calls=None)
        messages = [{"role": "user", "content": "Hello"}]
        assert connector._estimate_request_tokens(messages) == 0

    def test_returns_zero_when_max_tokens_is_none(self) -> None:
        connector = _make_connector(rate_limit_max_calls=10)
        messages = [{"role": "user", "content": "Hello"}]
        assert connector._estimate_request_tokens(messages) == 0

    def test_estimates_tokens_with_buffer(self) -> None:
        connector = _make_connector(
            rate_limit_max_calls=10,
            rate_limit_max_tokens=30_000,
        )
        messages = [
            {"role": "system", "content": "Be precise."},
            {"role": "user", "content": "Summarize this text."},
        ]

        with patch(
            "pazufa_corelib.llm.llm_connector.litellm.token_counter",
            side_effect=lambda model, text: len(text.split()),
        ):
            result = connector._estimate_request_tokens(messages)

        # "Be precise." = 2 words, "Summarize this text." = 3 words
        expected_input = 2 + 3
        assert result == expected_input + TOKEN_ESTIMATE_OUTPUT_BUFFER

    def test_returns_zero_when_token_counter_raises(self) -> None:
        """If litellm.token_counter raises, return 0 instead of propagating."""
        connector = _make_connector(
            rate_limit_max_calls=10,
            rate_limit_max_tokens=30_000,
        )
        messages = [{"role": "user", "content": "Hello"}]

        with patch(
            "pazufa_corelib.llm.llm_connector.litellm.token_counter",
            side_effect=Exception("unsupported model"),
        ):
            result = connector._estimate_request_tokens(messages)

        assert result == 0

    def test_handles_missing_content_key(self) -> None:
        """Messages without a 'content' key should not raise."""
        connector = _make_connector(
            rate_limit_max_calls=10,
            rate_limit_max_tokens=30_000,
        )
        messages: list[dict[str, str]] = [
            {"role": "assistant"},
            {"role": "user", "content": "Hello"},
        ]

        with patch(
            "pazufa_corelib.llm.llm_connector.litellm.token_counter",
            side_effect=lambda model, text: len(text.split()) if text else 0,
        ):
            result = connector._estimate_request_tokens(messages)

        # "" (empty fallback) = 0 words, "Hello" = 1 word
        assert result == 1 + TOKEN_ESTIMATE_OUTPUT_BUFFER

    def test_token_counter_failure_logs_at_error_level(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Token counter failure should be logged at ERROR, not WARNING."""
        import logging

        connector = _make_connector(
            rate_limit_max_calls=10,
            rate_limit_max_tokens=30_000,
        )
        messages = [{"role": "user", "content": "Hello"}]

        with patch(
            "pazufa_corelib.llm.llm_connector.litellm.token_counter",
            side_effect=Exception("unsupported model"),
        ):
            with caplog.at_level(
                logging.ERROR, logger="pazufa_corelib.llm.llm_connector"
            ):
                result = connector._estimate_request_tokens(messages)

        assert result == 0
        assert any(r.levelno == logging.ERROR for r in caplog.records)


# ---------------------------------------------------------------------------
# RateLimiter — acquire_slot with estimated_tokens exceeding max_tokens
# ---------------------------------------------------------------------------


class TestRateLimiterTokenExceedsBudget:
    """acquire_slot must raise immediately when estimated_tokens > max_tokens."""

    @pytest.mark.asyncio
    async def test_raises_when_single_request_exceeds_budget(self) -> None:
        """A request larger than the total token budget should raise ValueError."""
        limiter = RateLimiter(max_calls=100, per_seconds=60.0, max_tokens=1_000)
        with pytest.raises(ValueError, match="estimated_tokens.*exceeds max_tokens"):
            await limiter.acquire_slot(estimated_tokens=5_000)

    @pytest.mark.asyncio
    async def test_raises_on_empty_window_when_request_exceeds_budget(self) -> None:
        """Should also raise after the window has fully expired (empty _token_usage)."""
        limiter = RateLimiter(max_calls=100, per_seconds=60.0, max_tokens=2_000)
        # Manually drain the deque to simulate a fully-expired window.
        limiter._token_usage.clear()
        with pytest.raises(ValueError, match="estimated_tokens.*exceeds max_tokens"):
            await limiter.acquire_slot(estimated_tokens=2_001)

    @pytest.mark.asyncio
    async def test_exactly_at_budget_does_not_raise(self) -> None:
        """estimated_tokens == max_tokens is on the boundary and should be allowed."""
        limiter = RateLimiter(max_calls=100, per_seconds=60.0, max_tokens=5_000)
        # Should not raise — equal to budget is permitted.
        await limiter.acquire_slot(estimated_tokens=5_000)


# ---------------------------------------------------------------------------
# extract() — InstructorRetryException error classification
# ---------------------------------------------------------------------------


def _make_instructor_retry(
    failed_exceptions: list[Exception] | None = None,
    cause: Exception | None = None,
) -> "InstructorRetryException":
    """Build an InstructorRetryException with controlled failed_attempts."""
    from instructor.core import InstructorRetryException
    from instructor.core.exceptions import FailedAttempt

    failed_attempts = None
    if failed_exceptions is not None:
        failed_attempts = [
            FailedAttempt(
                attempt_number=i + 1,
                exception=exc,
                completion=None,
            )
            for i, exc in enumerate(failed_exceptions)
        ]

    # The real InstructorRetryException passes the last error as the first
    # positional arg (via tenacity's last_attempt._exception), so it ends up
    # in exc.args[0].  Replicate that here.
    last_exc = failed_exceptions[-1] if failed_exceptions else None
    exc = InstructorRetryException(
        last_exc,
        n_attempts=len(failed_exceptions) if failed_exceptions else 1,
        messages=[],
        last_completion=None,
        total_usage=MagicMock(),
        failed_attempts=failed_attempts,
    )
    if cause is not None:
        exc.__cause__ = cause
    return exc


class TestExtractErrorClassification:
    """Verify InstructorRetryException is correctly classified as either
    a validation error or a provider error based on failed_attempts."""

    @pytest.mark.asyncio
    async def test_rate_limit_in_retry_raises_rate_limit_error(self) -> None:
        connector = _make_connector(max_retries=0)
        mock_client = MagicMock()
        mock_client.chat.completions.create = AsyncMock(
            side_effect=_make_instructor_retry(
                failed_exceptions=[
                    litellm.RateLimitError("rate limited", "model", "provider")
                ],
            )
        )
        connector._instructor_client = mock_client

        with pytest.raises(LLMRateLimitError):
            await connector.extract(prompt="test", response_model=Keywords)

    @pytest.mark.asyncio
    async def test_auth_error_in_retry_raises_auth_error(self) -> None:
        connector = _make_connector(max_retries=0)
        mock_client = MagicMock()
        mock_client.chat.completions.create = AsyncMock(
            side_effect=_make_instructor_retry(
                failed_exceptions=[
                    litellm.AuthenticationError("bad key", "model", "provider")
                ],
            )
        )
        connector._instructor_client = mock_client

        with pytest.raises(LLMAuthenticationError):
            await connector.extract(prompt="test", response_model=Keywords)

    @pytest.mark.asyncio
    async def test_budget_error_in_retry_raises_quota_error(self) -> None:
        connector = _make_connector(max_retries=0)
        mock_client = MagicMock()
        mock_client.chat.completions.create = AsyncMock(
            side_effect=_make_instructor_retry(
                failed_exceptions=[
                    litellm.BudgetExceededError(current_cost=15.0, max_budget=10.0)
                ],
            )
        )
        connector._instructor_client = mock_client

        with pytest.raises(LLMQuotaExceededError):
            await connector.extract(prompt="test", response_model=Keywords)

    @pytest.mark.asyncio
    async def test_timeout_in_retry_raises_temporary_error(self) -> None:
        connector = _make_connector(max_retries=0)
        mock_client = MagicMock()
        mock_client.chat.completions.create = AsyncMock(
            side_effect=_make_instructor_retry(
                failed_exceptions=[litellm.Timeout("timed out", "model", "provider")],
            )
        )
        connector._instructor_client = mock_client

        with pytest.raises(LLMTemporaryProviderError):
            await connector.extract(prompt="test", response_model=Keywords)

    @pytest.mark.asyncio
    async def test_pure_validation_errors_still_raise_validation_error(self) -> None:
        from pydantic import ValidationError as PydanticValidationError

        connector = _make_connector(max_retries=0)

        # Create a real Pydantic ValidationError
        try:
            Keywords(sachgebiete="not_a_list", schlagworte="not_a_list")  # type: ignore[arg-type]
        except PydanticValidationError as ve:
            validation_exc = ve

        mock_client = MagicMock()
        mock_client.chat.completions.create = AsyncMock(
            side_effect=_make_instructor_retry(
                failed_exceptions=[validation_exc],
            )
        )
        connector._instructor_client = mock_client

        with pytest.raises(
            LLMValidationError, match="could not produce valid Keywords"
        ):
            await connector.extract(prompt="test", response_model=Keywords)

    @pytest.mark.asyncio
    async def test_last_attempt_provider_error_raises_provider_error(self) -> None:
        """When the last attempt is a provider error, it determines the classification
        regardless of earlier validation errors."""
        from pydantic import ValidationError as PydanticValidationError

        connector = _make_connector(max_retries=0)

        try:
            Keywords(sachgebiete="bad", schlagworte="bad")  # type: ignore[arg-type]
        except PydanticValidationError as ve:
            validation_exc = ve

        mock_client = MagicMock()
        mock_client.chat.completions.create = AsyncMock(
            side_effect=_make_instructor_retry(
                failed_exceptions=[
                    validation_exc,
                    litellm.RateLimitError("rate limited", "model", "provider"),
                ],
            )
        )
        connector._instructor_client = mock_client

        with pytest.raises(LLMRateLimitError):
            await connector.extract(prompt="test", response_model=Keywords)

    @pytest.mark.asyncio
    async def test_last_attempt_validation_error_raises_validation_error(self) -> None:
        """When the last attempt is a validation error, it determines the classification
        regardless of earlier provider errors."""
        from pydantic import ValidationError as PydanticValidationError

        connector = _make_connector(max_retries=0)

        try:
            Keywords(sachgebiete="bad", schlagworte="bad")  # type: ignore[arg-type]
        except PydanticValidationError as ve:
            validation_exc = ve

        mock_client = MagicMock()
        mock_client.chat.completions.create = AsyncMock(
            side_effect=_make_instructor_retry(
                failed_exceptions=[
                    litellm.RateLimitError("rate limited", "model", "provider"),
                    validation_exc,
                ],
            )
        )
        connector._instructor_client = mock_client

        with pytest.raises(
            LLMValidationError, match="could not produce valid Keywords"
        ):
            await connector.extract(prompt="test", response_model=Keywords)

    @pytest.mark.asyncio
    async def test_no_failed_attempts_falls_back_to_validation_error(self) -> None:
        """When failed_attempts is empty/None, fall back to LLMValidationError."""
        connector = _make_connector(max_retries=0)
        mock_client = MagicMock()
        mock_client.chat.completions.create = AsyncMock(
            side_effect=_make_instructor_retry(failed_exceptions=None)
        )
        connector._instructor_client = mock_client

        with pytest.raises(
            LLMValidationError, match="could not produce valid Keywords"
        ):
            await connector.extract(prompt="test", response_model=Keywords)

    @pytest.mark.asyncio
    async def test_cause_chain_fallback_detects_provider_error(self) -> None:
        """When failed_attempts has no provider errors but __cause__ does,
        the __cause__ chain is used."""
        connector = _make_connector(max_retries=0)
        mock_client = MagicMock()
        mock_client.chat.completions.create = AsyncMock(
            side_effect=_make_instructor_retry(
                failed_exceptions=[],
                cause=litellm.AuthenticationError("bad key", "model", "provider"),
            )
        )
        connector._instructor_client = mock_client

        with pytest.raises(LLMAuthenticationError):
            await connector.extract(prompt="test", response_model=Keywords)

    @pytest.mark.asyncio
    async def test_cause_chain_preserved(self) -> None:
        """The original InstructorRetryException is preserved as __cause__."""
        connector = _make_connector(max_retries=0)
        mock_client = MagicMock()
        retry_exc = _make_instructor_retry(
            failed_exceptions=[litellm.RateLimitError("limited", "model", "provider")],
        )
        mock_client.chat.completions.create = AsyncMock(side_effect=retry_exc)
        connector._instructor_client = mock_client

        with pytest.raises(LLMRateLimitError) as exc_info:
            await connector.extract(prompt="test", response_model=Keywords)

        assert exc_info.value.__cause__ is not None

    @pytest.mark.asyncio
    async def test_retryable_provider_error_gets_network_retry(self) -> None:
        """A retryable provider error (rate limit) extracted from
        InstructorRetryException should trigger network-level retries."""
        connector = _make_connector(max_retries=1)
        expected = Keywords(sachgebiete=["Justiz"], schlagworte=["Urteil"])

        mock_client = MagicMock()
        mock_client.chat.completions.create = AsyncMock(
            side_effect=[
                _make_instructor_retry(
                    failed_exceptions=[
                        litellm.RateLimitError("limited", "model", "provider")
                    ],
                ),
                expected,
            ]
        )
        connector._instructor_client = mock_client

        with patch("asyncio.sleep", new_callable=AsyncMock):
            result = await connector.extract(prompt="test", response_model=Keywords)

        assert result == expected
        assert mock_client.chat.completions.create.call_count == 2

    @pytest.mark.asyncio
    async def test_unknown_exception_in_retry_raises_generic_provider_error(
        self,
    ) -> None:
        """An unrecognised (non-litellm) exception inside
        InstructorRetryException falls through to generic LLMProviderError."""
        connector = _make_connector(max_retries=0)
        mock_client = MagicMock()
        mock_client.chat.completions.create = AsyncMock(
            side_effect=_make_instructor_retry(
                failed_exceptions=[RuntimeError("something unexpected")],
            )
        )
        connector._instructor_client = mock_client

        with pytest.raises(LLMProviderError, match="provider request failed"):
            await connector.extract(prompt="test", response_model=Keywords)


# ---------------------------------------------------------------------------
# summarize_dokument() and summarize_gesetzentwurf()
# ---------------------------------------------------------------------------


# Valid (>= min length, non-echo) summaries reused by the mock-return tests.
_SUMMARY_DOKUMENT = (
    "Eine allgemeine Zusammenfassung des Dokuments mit den wesentlichen "
    "Aussagen und ihrem Kontext."
)
_SUMMARY_GESETZENTWURF = (
    "Der Gesetzentwurf regelt die Verwaltung der Bezirke neu und legt ihre "
    "künftigen Aufgaben sowie deren Finanzierung fest."
)


class TestSummarizeDokument:
    """Tests for LLMConnector.summarize_dokument()."""

    @pytest.mark.asyncio
    async def test_returns_zusammenfassung_string(self) -> None:
        connector = _make_connector()
        with patch.object(
            connector,
            "extract",
            new=AsyncMock(
                return_value=ZusammenfassungResult(zusammenfassung=_SUMMARY_DOKUMENT)
            ),
        ):
            result = await connector.summarize_dokument(
                titel="Stellungnahme", text="Inhalt des Dokuments."
            )
        assert result == _SUMMARY_DOKUMENT

    @pytest.mark.asyncio
    async def test_empty_titel_raises(self) -> None:
        connector = _make_connector()
        with pytest.raises(ValueError):
            await connector.summarize_dokument(titel="   ", text="Inhalt.")

    @pytest.mark.asyncio
    async def test_empty_text_raises(self) -> None:
        connector = _make_connector()
        with pytest.raises(ValueError):
            await connector.summarize_dokument(titel="Titel", text="   ")

    @pytest.mark.asyncio
    async def test_prompt_contains_titel_and_text(self) -> None:
        connector = _make_connector()
        captured: list[str] = []

        async def capture_extract(
            prompt: str, response_model: type, **kwargs: object
        ) -> ZusammenfassungResult:
            captured.append(prompt)
            return ZusammenfassungResult(zusammenfassung=_SUMMARY_DOKUMENT)

        with patch.object(connector, "extract", new=capture_extract):
            await connector.summarize_dokument(
                titel="Mein Titel", text="Mein Textinhalt."
            )

        assert len(captured) == 1
        assert "Mein Titel" in captured[0]
        assert "Mein Textinhalt." in captured[0]


class TestSummarizeGesetzentwurf:
    """Tests for LLMConnector.summarize_gesetzentwurf()."""

    @pytest.mark.asyncio
    async def test_returns_zusammenfassung_string(self) -> None:
        connector = _make_connector()
        with patch.object(
            connector,
            "extract",
            new=AsyncMock(
                return_value=ZusammenfassungResult(
                    zusammenfassung=_SUMMARY_GESETZENTWURF
                )
            ),
        ):
            result = await connector.summarize_gesetzentwurf(
                titel="Gesetzentwurf", text="Normtext."
            )
        assert result == _SUMMARY_GESETZENTWURF

    @pytest.mark.asyncio
    async def test_empty_titel_raises(self) -> None:
        connector = _make_connector()
        with pytest.raises(ValueError):
            await connector.summarize_gesetzentwurf(titel="   ", text="Normtext.")

    @pytest.mark.asyncio
    async def test_empty_text_raises(self) -> None:
        connector = _make_connector()
        with pytest.raises(ValueError):
            await connector.summarize_gesetzentwurf(titel="Titel", text="   ")

    @pytest.mark.asyncio
    async def test_prompt_contains_titel_and_text(self) -> None:
        connector = _make_connector()
        captured: list[str] = []

        async def capture_extract(
            prompt: str, response_model: type, **kwargs: object
        ) -> ZusammenfassungResult:
            captured.append(prompt)
            return ZusammenfassungResult(zusammenfassung=_SUMMARY_DOKUMENT)

        with patch.object(connector, "extract", new=capture_extract):
            await connector.summarize_gesetzentwurf(
                titel="Entwurf Schulgesetz", text="Gesetzestext."
            )

        assert len(captured) == 1
        assert "Entwurf Schulgesetz" in captured[0]
        assert "Gesetzestext." in captured[0]

    @pytest.mark.asyncio
    async def test_uses_different_prompt_than_dokument(self) -> None:
        """Gesetzentwurf method uses a more specific prompt than summarize_dokument."""
        connector = _make_connector()
        gesetzentwurf_prompts: list[str] = []
        dokument_prompts: list[str] = []

        async def capture_gesetzentwurf(
            prompt: str, response_model: type, **kwargs: object
        ) -> ZusammenfassungResult:
            gesetzentwurf_prompts.append(prompt)
            return ZusammenfassungResult(zusammenfassung=_SUMMARY_DOKUMENT)

        async def capture_dokument(
            prompt: str, response_model: type, **kwargs: object
        ) -> ZusammenfassungResult:
            dokument_prompts.append(prompt)
            return ZusammenfassungResult(zusammenfassung=_SUMMARY_DOKUMENT)

        with patch.object(connector, "extract", new=capture_gesetzentwurf):
            await connector.summarize_gesetzentwurf(titel="T", text="Text.")
        with patch.object(connector, "extract", new=capture_dokument):
            await connector.summarize_dokument(titel="T", text="Text.")

        assert gesetzentwurf_prompts[0] != dokument_prompts[0]
        # Gesetzentwurf prompt must contain law-specific structure.
        assert "Geänderte Vorschriften" in gesetzentwurf_prompts[0]
        assert "Inkrafttreten" in gesetzentwurf_prompts[0]
        # Generic prompt must not contain Gesetzentwurf-specific structure.
        assert "Geänderte Vorschriften" not in dokument_prompts[0]
        assert "Inkrafttreten" not in dokument_prompts[0]
