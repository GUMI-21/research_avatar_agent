"""Tests for runtime LLM configuration and provider adapters."""

import io
import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import yaml
from fastapi import FastAPI, status
from pydantic import SecretStr
from sqlalchemy import select

from app.adapters.llm import (
    DeepSeekAdapter,
    GeminiAdapter,
    LLMClientConfig,
    LLMRequest,
    LLMToolDefinition,
    OpenAIAdapter,
)
from app.adapters.llm.errors import (
    LLMConfigurationError,
    LLMProviderError,
    LLMTimeoutError,
)
from app.api.errors import llm_http_exception
from app.api.router import api_router
from app.core.database import Base, Database
from app.core.llm_catalog import LLM_PROVIDER_CATALOG
from app.core.settings import (
    LLMProviderSettings,
    LLMSettings,
    Settings,
    load_settings,
)
from app.models import LLMCredentialRecord
from app.schemas.llm import LLMConfigRequest, LLMProvider
from app.services.llm_credentials import LLMCredentialStore
from app.services.llm_runtime import LLMRuntime
from logs import log


def make_llm_settings() -> LLMSettings:
    """Create provider defaults without reading local environment files."""
    return LLMSettings(
        default_provider=LLMProvider.MOCK,
        timeout_seconds=10,
        max_output_tokens=256,
        openai=LLMProviderSettings(
            model="gpt-5.6-luna",
            base_url="https://api.openai.com/v1",
        ),
        gemini=LLMProviderSettings(
            model="gemini-3.5-flash",
            base_url="https://generativelanguage.googleapis.com/v1beta",
        ),
        deepseek=LLMProviderSettings(
            model="deepseek-v4-flash",
            base_url="https://api.deepseek.com",
        ),
    )


def make_client_config(provider: LLMProvider, base_url: str, model: str) -> LLMClientConfig:
    """Create an adapter config with a non-secret test key."""
    return LLMClientConfig(
        provider=provider,
        model=model,
        base_url=base_url,
        api_key=SecretStr("test-key"),
        timeout_seconds=1,
        max_output_tokens=128,
    )


def make_request() -> LLMRequest:
    return LLMRequest(
        request_id="req_test",
        session_id="unity-demo",
        message="Hello",
        instructions="Follow the Agent instructions.",
    )


def make_tool_request() -> LLMRequest:
    return LLMRequest(
        request_id="req_tool", session_id="agent-demo", message="List files",
        tools=(LLMToolDefinition(
            "list_files", "List accessible files",
            {"type": "object", "properties": {"path": {"type": "string"}},
             "required": ["path"]},
        ),),
    )


class LLMRuntimeConfigurationTest(unittest.TestCase):
    """Verify defaults, secret handling, and safe endpoint overrides."""

    def test_provider_only_uses_defaults_and_environment_key(self) -> None:
        runtime = LLMRuntime(make_llm_settings())
        with patch.dict(os.environ, {"OPENAI_API_KEY": "environment-secret"}):
            response = runtime.configure(
                LLMConfigRequest(provider=LLMProvider.OPENAI)
            )

        self.assertEqual(response.model, "gpt-5.6-luna")
        self.assertEqual(response.base_url, "https://api.openai.com/v1")
        self.assertTrue(response.api_key_configured)
        self.assertEqual(response.api_key_source, "environment")
        self.assertNotIn("api_key", response.model_dump())

    def test_client_keeps_separate_provider_credentials(self) -> None:
        runtime = LLMRuntime(make_llm_settings())
        runtime.configure(
            LLMConfigRequest(provider=LLMProvider.OPENAI, api_key="openai-key"),
            "client-a",
        )
        runtime.configure(
            LLMConfigRequest(provider=LLMProvider.DEEPSEEK, api_key="deepseek-key"),
            "client-a",
        )
        restored = runtime.configure(
            LLMConfigRequest(provider=LLMProvider.OPENAI), "client-a"
        )

        self.assertEqual(restored.provider, LLMProvider.OPENAI)
        self.assertTrue(restored.api_key_configured)
        self.assertEqual(
            runtime._config_for("client-a", LLMProvider.DEEPSEEK).provider,
            LLMProvider.DEEPSEEK,
        )
        self.assertEqual(runtime.current_config("client-b").provider, LLMProvider.MOCK)

    def test_request_key_is_not_logged_or_returned(self) -> None:
        runtime = LLMRuntime(make_llm_settings())
        stream = io.StringIO()
        sink_id = log.add(stream, format="{message}")
        try:
            response = runtime.configure(
                LLMConfigRequest(
                    provider=LLMProvider.DEEPSEEK,
                    api_key="request-secret",
                )
            )
            log.complete()
        finally:
            log.remove(sink_id)

        self.assertNotIn("api_key", response.model_dump())
        self.assertNotIn("request-secret", stream.getvalue())

    def test_environment_key_cannot_be_sent_to_custom_base_url(self) -> None:
        runtime = LLMRuntime(make_llm_settings())
        with patch.dict(os.environ, {"OPENAI_API_KEY": "environment-secret"}):
            with self.assertRaises(LLMConfigurationError):
                runtime.configure(
                    LLMConfigRequest(
                        provider=LLMProvider.OPENAI,
                        base_url="https://proxy.example.com/v1",
                    )
                )

    def test_config_example_validates_as_complete_settings(self) -> None:
        config_path = Path(__file__).parents[1] / "config" / "config_example.yaml"
        raw_config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        raw_config["environment"] = "debug"

        settings = Settings.model_validate(raw_config)

        self.assertEqual(
            settings.database.url,
            "sqlite+aiosqlite:///data/personal_agent.db",
        )
        self.assertEqual(settings.llm.default_provider, LLMProvider.MOCK)
        self.assertFalse(settings.demo.enabled)
        catalog_map = {item.provider: item for item in LLM_PROVIDER_CATALOG.providers}
        self.assertEqual(
            [item.model for item in catalog_map[LLMProvider.OPENAI].models],
            ["gpt-6-luna", "gpt-6.1-terra", "gpt-6.2-sol", "gpt-6.3-astra"],
        )
        self.assertEqual(
            [(item.model, item.display_name) for item in catalog_map[LLMProvider.GEMINI].models],
            [
                ("gemini-3.8-flash", "Gemini 3.8 Flash (Free Tier)"),
                ("gemini-4-hydrogen", "Gemini 4 Hydrogen (Free Tier)"),
                ("gemini-3.5-flash-lite", "Gemini 3.5 Flash-Lite (Free Tier)"),
                ("gemini-4-neon", "Gemini 4 Neon (Paid)"),
                ("gemini-4-carbon", "Gemini 4 Carbon (Paid)"),
            ],
        )
        self.assertEqual(
            [item.model for item in catalog_map[LLMProvider.DEEPSEEK].models],
            ["deepseek-flash", "deepseek-v4-pro"],
        )
        catalog = {item.provider: item for item in LLM_PROVIDER_CATALOG.providers}
        for provider in (
            LLMProvider.OPENAI,
            LLMProvider.GEMINI,
            LLMProvider.DEEPSEEK,
        ):
            defaults = getattr(settings.llm, provider.value)
            self.assertEqual(catalog[provider].default_model, defaults.model)

    def test_docker_config_uses_container_network_settings(self) -> None:
        settings = load_settings("docker")

        self.assertEqual(settings.server.host, "0.0.0.0")
        self.assertFalse(settings.server.reload)
        self.assertEqual(
            settings.database.url,
            "sqlite+aiosqlite:////app/runtime/data/personal_agent.db",
        )
        self.assertEqual(settings.llm.default_provider, LLMProvider.MOCK)


class RuntimeAPIIntegrationTest(unittest.IsolatedAsyncioTestCase):
    """Verify the shared config route updates chat without external calls."""

    async def test_configuration_updates_chat_runtime(self) -> None:
        app = FastAPI()
        app.state.llm_runtime = LLMRuntime(make_llm_settings())
        app.include_router(api_router)

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as client:
            provider_response = await client.post(
                "/api/v1/llm/config",
                json={"provider": "deepseek", "api_key": "test-key"},
                headers={"X-Client-ID": "client-a"},
            )
            current_response = await client.get(
                "/api/v1/llm/config", headers={"X-Client-ID": "client-a"}
            )
            mock_response = await client.post(
                "/api/v1/llm/config",
                json={"provider": "mock"},
                headers={"X-Client-ID": "client-a"},
            )
            chat_response = await client.post(
                "/api/v1/unity/chat",
                json={"session_id": "unity-demo", "message": "Hello"},
            )

        self.assertEqual(provider_response.status_code, status.HTTP_200_OK)
        self.assertNotIn("api_key", provider_response.json())
        self.assertEqual(current_response.json()["provider"], "deepseek")
        self.assertNotIn("api_key", current_response.json())
        self.assertEqual(mock_response.json()["provider"], "mock")
        self.assertEqual(chat_response.status_code, status.HTTP_200_OK)
        self.assertEqual(chat_response.json()["reply"], "Echo: Hello")

    async def test_runtime_config_is_isolated_by_client_id(self) -> None:
        app = FastAPI()
        app.state.llm_runtime = LLMRuntime(make_llm_settings())
        app.include_router(api_router)
        transport = httpx.ASGITransport(app=app)

        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            await client.post(
                "/api/v1/llm/config",
                json={"provider": "deepseek", "api_key": "client-a-secret"},
                headers={"X-Client-ID": "client-a"},
            )
            client_a = await client.get(
                "/api/v1/llm/config", headers={"X-Client-ID": "client-a"}
            )
            client_b = await client.get(
                "/api/v1/llm/config", headers={"X-Client-ID": "client-b"}
            )

        self.assertEqual(client_a.json()["provider"], "deepseek")
        self.assertTrue(client_a.json()["api_key_configured"])
        self.assertEqual(client_b.json()["provider"], "mock")
        self.assertFalse(client_b.json()["api_key_configured"])
        self.assertNotIn("client-a-secret", client_a.text + client_b.text)

    async def test_api_key_is_encrypted_and_restored_by_client_id(self) -> None:
        database = Database("sqlite+aiosqlite:///:memory:")
        async with database.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        key_path = Path(self._testMethodName + ".key")
        try:
            store = LLMCredentialStore(database, key_path)
            app = FastAPI()
            app.state.llm_runtime = LLMRuntime(make_llm_settings())
            app.state.llm_credentials = store
            app.include_router(api_router)
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://testserver"
            ) as client:
                response = await client.post(
                    "/api/v1/llm/config",
                    json={"provider": "deepseek", "api_key": "persisted-secret"},
                    headers={"X-Client-ID": "client-a"},
                )

            async with database.session() as session:
                record = (
                    await session.execute(select(LLMCredentialRecord))
                ).scalar_one()
            restored = LLMRuntime(make_llm_settings())
            await store.restore(restored)

            self.assertEqual(response.status_code, status.HTTP_200_OK)
            self.assertNotIn("persisted-secret", record.api_key_ciphertext)
            self.assertEqual(
                restored.current_config("client-a").provider.value, "deepseek"
            )
            self.assertEqual(
                restored.current_config("client-b").provider.value, "mock"
            )
        finally:
            await database.dispose()
            key_path.unlink(missing_ok=True)

    async def test_provider_presets_are_valid_config_requests(self) -> None:
        app = FastAPI()
        app.state.llm_runtime = LLMRuntime(make_llm_settings())
        app.include_router(api_router)

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as client:
            response = await client.get("/api/v1/llm/providers")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        providers = response.json()["providers"]
        self.assertEqual(
            {item["provider"] for item in providers},
            {"mock", "openai", "gemini", "deepseek"},
        )
        for provider in providers:
            models = provider["models"]
            self.assertIn(provider["default_model"], {m["model"] for m in models})
            for model in models:
                request = LLMConfigRequest.model_validate(model["config"])
                self.assertEqual(request.provider.value, provider["provider"])
                self.assertEqual(request.model, model["model"])


class ProviderAdapterTest(unittest.IsolatedAsyncioTestCase):
    """Verify provider formats with in-process transports only."""

    async def test_openai_responses_format(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            payload = json.loads(request.content)
            self.assertEqual(request.url.path, "/v1/responses")
            self.assertEqual(request.headers["Authorization"], "Bearer test-key")
            self.assertEqual(payload["model"], "gpt-5.6-luna")
            self.assertEqual(payload["instructions"], "Follow the Agent instructions.")
            return httpx.Response(
                200,
                json={
                    "output": [
                        {
                            "type": "message",
                            "content": [
                                {"type": "output_text", "text": "OpenAI reply"}
                            ],
                        }
                    ]
                },
            )

        adapter = OpenAIAdapter(
            make_client_config(
                LLMProvider.OPENAI,
                "https://api.openai.com/v1",
                "gpt-5.6-luna",
            ),
            transport=httpx.MockTransport(handler),
        )

        result = await adapter.generate(make_request())

        self.assertEqual(result.text, "OpenAI reply")

    async def test_openai_responses_stream_yields_text_deltas(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            payload = json.loads(request.content)
            self.assertTrue(payload["stream"])
            self.assertEqual(payload["instructions"], "Follow the Agent instructions.")
            body = "\n\n".join(
                [
                    'event: response.created\ndata: {"type":"response.created"}',
                    'event: response.output_text.delta\ndata: '
                    '{"type":"response.output_text.delta","delta":"Hel"}',
                    'event: response.output_text.delta\ndata: '
                    '{"type":"response.output_text.delta","delta":"lo"}',
                    'event: response.completed\ndata: '
                    '{"type":"response.completed","response":{"usage":'
                    '{"input_tokens":12,"output_tokens":3,'
                    '"input_tokens_details":{"cached_tokens":4,'
                    '"cache_write_tokens":1}}}}',
                ]
            )
            return httpx.Response(
                200,
                text=body,
                headers={"Content-Type": "text/event-stream"},
            )

        adapter = OpenAIAdapter(
            make_client_config(
                LLMProvider.OPENAI,
                "https://api.openai.com/v1",
                "gpt-5.6-luna",
            ),
            transport=httpx.MockTransport(handler),
        )

        chunks = [chunk async for chunk in adapter.stream(make_request())]

        self.assertEqual([chunk.text for chunk in chunks], ["Hel", "lo", ""])
        usage = chunks[-1].usage
        self.assertIsNotNone(usage)
        assert usage is not None
        self.assertEqual(usage.input_tokens, 12)
        self.assertEqual(usage.output_tokens, 3)
        self.assertEqual(usage.cache_read_tokens, 4)
        self.assertEqual(usage.cache_write_tokens, 1)

    async def test_openai_stream_normalizes_function_call(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            payload = json.loads(request.content)
            tool = payload["tools"][0]
            self.assertEqual(tool["type"], "function")
            self.assertEqual(tool["name"], "delegate_to_agent")
            self.assertTrue(tool["strict"])
            self.assertFalse(payload["parallel_tool_calls"])
            body = "\n\n".join(
                [
                    'data: {"type":"response.output_item.done","item":'
                    '{"type":"function_call","name":"delegate_to_agent",'
                    '"arguments":"{\\"target_agent_id\\":\\"agent-2\\",'
                    '\\"task_summary\\":\\"Review\\"}"}}',
                    'data: {"type":"response.completed","response":'
                    '{"usage":{"input_tokens":9,"output_tokens":4}}}',
                ]
            )
            return httpx.Response(
                200, text=body, headers={"Content-Type": "text/event-stream"}
            )

        adapter = OpenAIAdapter(
            make_client_config(
                LLMProvider.OPENAI,
                "https://api.openai.com/v1",
                "gpt-5.6-luna",
            ),
            transport=httpx.MockTransport(handler),
        )
        request = make_request()
        request = LLMRequest(
            request_id=request.request_id,
            session_id=request.session_id,
            message=request.message,
            instructions=request.instructions,
            tools=(
                LLMToolDefinition(
                    "delegate_to_agent",
                    "Delegate work",
                    {"type": "object", "properties": {}},
                ),
            ),
        )

        chunks = [chunk async for chunk in adapter.stream(request)]

        tool_call = chunks[0].tool_call
        usage = chunks[-1].usage
        self.assertIsNotNone(tool_call)
        self.assertIsNotNone(usage)
        assert tool_call is not None
        assert usage is not None
        self.assertEqual(tool_call.name, "delegate_to_agent")
        self.assertEqual(tool_call.arguments["target_agent_id"], "agent-2")
        self.assertEqual(usage.input_tokens, 9)

    async def test_gemini_generate_content_format(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            payload = json.loads(request.content)
            self.assertEqual(
                request.url.path,
                "/v1beta/models/gemini-3.5-flash:generateContent",
            )
            self.assertEqual(request.headers["x-goog-api-key"], "test-key")
            self.assertEqual(
                payload["systemInstruction"]["parts"][0]["text"],
                "Follow the Agent instructions.",
            )
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {"content": {"parts": [{"text": "Gemini reply"}]}}
                    ]
                },
            )

        adapter = GeminiAdapter(
            make_client_config(
                LLMProvider.GEMINI,
                "https://generativelanguage.googleapis.com/v1beta",
                "gemini-3.5-flash",
            ),
            transport=httpx.MockTransport(handler),
        )

        result = await adapter.generate(make_request())

        self.assertEqual(result.text, "Gemini reply")

    async def test_gemini_stream_yields_answer_parts(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            payload = json.loads(request.content)
            self.assertEqual(
                request.url.path,
                "/v1beta/models/gemini-3.5-flash:streamGenerateContent",
            )
            self.assertEqual(request.url.params["alt"], "sse")
            self.assertEqual(
                payload["systemInstruction"]["parts"][0]["text"],
                "Follow the Agent instructions.",
            )
            body = "\n\n".join(
                [
                    'data: {"candidates":[{"content":{"parts":['
                    '{"text":"hidden","thought":true},'
                    '{"text":"Gemini "}]}}]}',
                    'data: {"candidates":[{"content":{"parts":['
                    '{"text":"reply"}]},"finishReason":"STOP"}],'
                    '"usageMetadata":{"promptTokenCount":8,'
                    '"candidatesTokenCount":2,"thoughtsTokenCount":5,'
                    '"cachedContentTokenCount":3}}',
                ]
            )
            return httpx.Response(
                200,
                text=body,
                headers={"Content-Type": "text/event-stream"},
            )

        adapter = GeminiAdapter(
            make_client_config(
                LLMProvider.GEMINI,
                "https://generativelanguage.googleapis.com/v1beta",
                "gemini-3.5-flash",
            ),
            transport=httpx.MockTransport(handler),
        )

        chunks = [chunk async for chunk in adapter.stream(make_request())]

        self.assertEqual(
            [chunk.text for chunk in chunks], ["Gemini ", "reply", ""]
        )
        usage = chunks[-1].usage
        self.assertIsNotNone(usage)
        assert usage is not None
        self.assertEqual(usage.input_tokens, 8)
        self.assertEqual(usage.output_tokens, 7)
        self.assertEqual(usage.cache_read_tokens, 3)

    async def test_gemini_stream_normalizes_tool_call(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            declaration = json.loads(request.content)["tools"][0]["functionDeclarations"][0]
            self.assertEqual(declaration["name"], "list_files")
            self.assertEqual(declaration["parametersJsonSchema"]["required"], ["path"])
            return httpx.Response(200, text='data: {"candidates":[{"content":{"parts":['
                                  '{"functionCall":{"name":"list_files","args":{"path":"."}}}'
                                  ']}}]}\n\n', headers={"Content-Type": "text/event-stream"})

        adapter = GeminiAdapter(make_client_config(
            LLMProvider.GEMINI, "https://generativelanguage.googleapis.com/v1beta",
            "gemini-3.5-flash"), transport=httpx.MockTransport(handler))
        chunks = [chunk async for chunk in adapter.stream(make_tool_request())]
        self.assertEqual(chunks[0].tool_call.name, "list_files")
        self.assertEqual(chunks[0].tool_call.arguments, {"path": "."})

    async def test_deepseek_chat_completions_format(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            payload = json.loads(request.content)
            self.assertEqual(request.url.path, "/chat/completions")
            self.assertEqual(payload["model"], "deepseek-v4-flash")
            self.assertEqual(payload["messages"][0]["role"], "system")
            self.assertEqual(payload["messages"][1]["role"], "user")
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {"message": {"content": "DeepSeek reply"}}
                    ]
                },
            )

        adapter = DeepSeekAdapter(
            make_client_config(
                LLMProvider.DEEPSEEK,
                "https://api.deepseek.com",
                "deepseek-v4-flash",
            ),
            transport=httpx.MockTransport(handler),
        )

        result = await adapter.generate(make_request())

        self.assertEqual(result.text, "DeepSeek reply")

    async def test_deepseek_stream_yields_answer_deltas(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            payload = json.loads(request.content)
            self.assertEqual(request.url.path, "/chat/completions")
            self.assertTrue(payload["stream"])
            self.assertTrue(payload["stream_options"]["include_usage"])
            self.assertEqual(payload["messages"][0]["role"], "system")
            self.assertEqual(payload["messages"][1]["role"], "user")
            body = "\n\n".join(
                [
                    'data: {"choices":[{"delta":{"role":"assistant"}}]}',
                    'data: {"choices":[{"delta":{"reasoning_content":"hidden"}}]}',
                    'data: {"choices":[{"delta":{"content":"Deep"}}]}',
                    'data: {"choices":[{"delta":{"content":"Seek"}}]}',
                    'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}',
                    'data: {"choices":[],"usage":{"prompt_tokens":10,'
                    '"completion_tokens":2,"prompt_cache_hit_tokens":6,'
                    '"prompt_cache_miss_tokens":4}}',
                    "data: [DONE]",
                ]
            )
            return httpx.Response(
                200,
                text=body,
                headers={"Content-Type": "text/event-stream"},
            )

        adapter = DeepSeekAdapter(
            make_client_config(
                LLMProvider.DEEPSEEK,
                "https://api.deepseek.com",
                "deepseek-v4-flash",
            ),
            transport=httpx.MockTransport(handler),
        )

        chunks = [chunk async for chunk in adapter.stream(make_request())]

        self.assertEqual([chunk.text for chunk in chunks], ["Deep", "Seek", ""])
        usage = chunks[-1].usage
        self.assertIsNotNone(usage)
        assert usage is not None
        self.assertEqual(usage.input_tokens, 10)
        self.assertEqual(usage.output_tokens, 2)
        self.assertEqual(usage.cache_read_tokens, 6)

    async def test_deepseek_stream_assembles_tool_call(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            tool = json.loads(request.content)["tools"][0]["function"]
            self.assertEqual(tool["name"], "list_files")
            body = "\n\n".join([
                'data: {"choices":[{"delta":{"tool_calls":[{"index":0,'
                '"function":{"name":"list_files","arguments":"{\\"path\\":"}}]}}]}',
                'data: {"choices":[{"delta":{"tool_calls":[{"index":0,'
                '"function":{"arguments":"\\".\\"}"}}]}}]}',
                'data: {"choices":[],"usage":{"prompt_tokens":7,"completion_tokens":4}}',
                'data: [DONE]',
            ])
            return httpx.Response(200, text=body, headers={"Content-Type": "text/event-stream"})

        adapter = DeepSeekAdapter(make_client_config(
            LLMProvider.DEEPSEEK, "https://api.deepseek.com", "deepseek-v4-flash"),
            transport=httpx.MockTransport(handler))
        chunks = [chunk async for chunk in adapter.stream(make_tool_request())]
        self.assertEqual(chunks[0].tool_call.name, "list_files")
        self.assertEqual(chunks[0].tool_call.arguments, {"path": "."})
        self.assertEqual(chunks[-1].usage.input_tokens, 7)

    async def test_timeout_is_converted(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("test timeout", request=request)

        adapter = OpenAIAdapter(
            make_client_config(
                LLMProvider.OPENAI,
                "https://api.openai.com/v1",
                "gpt-5.6-luna",
            ),
            transport=httpx.MockTransport(handler),
        )

        with self.assertRaises(LLMTimeoutError):
            await adapter.generate(make_request())


class LLMHTTPErrorTest(unittest.TestCase):
    """Verify stable HTTP status conversion."""

    def test_timeout_maps_to_gateway_timeout(self) -> None:
        error = llm_http_exception(LLMTimeoutError(LLMProvider.OPENAI))
        self.assertEqual(error.status_code, status.HTTP_504_GATEWAY_TIMEOUT)

    def test_provider_error_maps_to_bad_gateway(self) -> None:
        error = llm_http_exception(
            LLMProviderError(LLMProvider.GEMINI, "provider failed")
        )
        self.assertEqual(error.status_code, status.HTTP_502_BAD_GATEWAY)


if __name__ == "__main__":
    unittest.main()
