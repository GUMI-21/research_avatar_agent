"""In-memory LLM provider selections scoped by client ID."""

import os
from dataclasses import replace
from collections.abc import AsyncIterator
from time import perf_counter

from pydantic import SecretStr

from app.adapters.llm import (
    DeepSeekAdapter,
    GeminiAdapter,
    LLMClient,
    LLMClientConfig,
    LLMRequest,
    LLMResult,
    LLMStreamChunk,
    MockLLMAdapter,
    OpenAIAdapter,
)
from app.adapters.llm.errors import LLMConfigurationError, LLMError
from app.core.settings import LLMSettings
from app.schemas.llm import LLMConfigRequest, LLMConfigResponse, LLMProvider
from logs import log

API_KEY_ENVIRONMENTS: dict[LLMProvider, tuple[str, ...]] = {
    LLMProvider.OPENAI: ("OPENAI_API_KEY",),
    LLMProvider.GEMINI: ("GOOGLE_API_KEY", "GEMINI_API_KEY"),
    LLMProvider.DEEPSEEK: ("DEEPSEEK_API_KEY",),
}


class LLMRuntime(LLMClient):
    """Resolve runtime configuration and delegate to the selected adapter."""

    def __init__(self, settings: LLMSettings) -> None:
        self._settings = settings
        self._client_configs: dict[
            tuple[str, LLMProvider], tuple[LLMClientConfig, str]
        ] = {}
        self._active_providers: dict[str, LLMProvider] = {}
        self._config = LLMClientConfig(
            provider=LLMProvider.MOCK,
            model="mock-echo",
            base_url="mock://local",
            api_key=None,
            timeout_seconds=settings.timeout_seconds,
            max_output_tokens=settings.max_output_tokens,
        )
        self._api_key_source = "not_required"
        if settings.default_provider is not LLMProvider.MOCK:
            self.configure(LLMConfigRequest(provider=settings.default_provider))

    def configure(
        self, request: LLMConfigRequest, client_id: str | None = None
    ) -> LLMConfigResponse:
        """Atomically replace the active in-memory provider configuration."""
        if request.provider is LLMProvider.MOCK:
            config = LLMClientConfig(
                provider=LLMProvider.MOCK,
                model="mock-echo",
                base_url="mock://local",
                api_key=None,
                timeout_seconds=self._settings.timeout_seconds,
                max_output_tokens=self._settings.max_output_tokens,
            )
            return self._store_config(client_id, config, "not_required")

        defaults = getattr(self._settings, request.provider.value)
        api_key, api_key_source = self._resolve_api_key(request, client_id)
        base_url = str(request.base_url or defaults.base_url).rstrip("/")
        default_base_url = str(defaults.base_url).rstrip("/")
        if api_key_source == "environment" and base_url != default_base_url:
            raise LLMConfigurationError(
                "Custom base_url requires api_key in the same request"
            )
        model = request.model.strip() if request.model else defaults.model

        config = LLMClientConfig(
            provider=request.provider,
            model=model,
            base_url=base_url,
            api_key=api_key,
            timeout_seconds=self._settings.timeout_seconds,
            max_output_tokens=self._settings.max_output_tokens,
        )
        log.info(
            "LLM configured provider={} model={} base_url={} api_key_source={}",
            request.provider.value,
            model,
            base_url,
            api_key_source,
        )
        return self._store_config(client_id, config, api_key_source)

    def current_config(self, client_id: str | None = None) -> LLMConfigResponse:
        """Return one client's safe summary without exposing its API key."""
        if client_id is None:
            config, source = self._config, self._api_key_source
        else:
            provider = self._active_providers.get(client_id)
            config, source = self._client_configs.get(
                (client_id, provider), (self._config, self._api_key_source)
            )
        return LLMConfigResponse(
            provider=config.provider,
            model=config.model,
            base_url=config.base_url,
            api_key_configured=config.api_key is not None,
            api_key_source=source,
        )

    def _store_config(
        self, client_id: str | None, config: LLMClientConfig, source: str
    ) -> LLMConfigResponse:
        if client_id is None:
            self._config, self._api_key_source = config, source
        else:
            self._client_configs[(client_id, config.provider)] = (config, source)
            self._active_providers[client_id] = config.provider
        return self.current_config(client_id)

    def _config_for(
        self, client_id: str | None, provider: LLMProvider | None
    ) -> LLMClientConfig:
        if client_id is None:
            return self._config
        selected = provider or self._active_providers.get(client_id)
        stored = self._client_configs.get((client_id, selected))
        if stored is not None:
            return stored[0]
        if selected is None or selected is self._config.provider:
            return self._config
        raise LLMConfigurationError(
            f"Provider {selected.value} is not configured for this workspace"
        )

    async def generate(self, request: LLMRequest) -> LLMResult:
        """Generate text with the provider active at the start of this call."""
        base_config = self._config_for(request.client_id, request.provider)
        config = (
            replace(base_config, model=request.model)
            if request.model else base_config
        )
        adapter = self._build_adapter(config)
        started_at = perf_counter()
        try:
            result = await adapter.generate(request)
        except LLMError as error:
            elapsed_ms = int((perf_counter() - started_at) * 1000)
            log.warning(
                "LLM request failed request_id={} provider={} model={} "
                "elapsed_ms={} error_type={} status_code={}",
                request.request_id,
                config.provider.value,
                config.model,
                elapsed_ms,
                type(error).__name__,
                getattr(error, "status_code", None),
            )
            raise

        elapsed_ms = int((perf_counter() - started_at) * 1000)
        log.info(
            "LLM request completed request_id={} provider={} model={} elapsed_ms={}",
            request.request_id,
            config.provider.value,
            config.model,
            elapsed_ms,
        )
        return result

    async def stream(
        self, request: LLMRequest
    ) -> AsyncIterator[LLMStreamChunk]:
        """Stream with the provider active at the start of this call."""
        base_config = self._config_for(request.client_id, request.provider)
        config = (
            replace(base_config, model=request.model)
            if request.model else base_config
        )
        adapter = self._build_adapter(config)
        started_at = perf_counter()
        try:
            async for chunk in adapter.stream(request):
                yield chunk
        except LLMError as error:
            log.warning(
                "LLM stream failed request_id={} provider={} model={} "
                "elapsed_ms={} error_type={} status_code={}",
                request.request_id,
                config.provider.value,
                config.model,
                int((perf_counter() - started_at) * 1000),
                type(error).__name__,
                getattr(error, "status_code", None),
            )
            raise
        log.info(
            "LLM stream completed request_id={} provider={} model={} elapsed_ms={}",
            request.request_id,
            config.provider.value,
            config.model,
            int((perf_counter() - started_at) * 1000),
        )

    def _resolve_api_key(
        self, request: LLMConfigRequest, client_id: str | None
    ) -> tuple[SecretStr, str]:
        if request.api_key is not None:
            return request.api_key, "request"
        if client_id is not None:
            stored = self._client_configs.get((client_id, request.provider))
            if stored is not None and stored[0].api_key is not None:
                return stored[0].api_key, stored[1]

        for environment_name in API_KEY_ENVIRONMENTS[request.provider]:
            value = os.getenv(environment_name)
            if value:
                return SecretStr(value), "environment"

        environment_names = " or ".join(API_KEY_ENVIRONMENTS[request.provider])
        raise LLMConfigurationError(
            f"API key is required; send api_key or set {environment_names}"
        )

    @staticmethod
    def _build_adapter(config: LLMClientConfig) -> LLMClient:
        if config.provider is LLMProvider.MOCK:
            return MockLLMAdapter()
        if config.provider is LLMProvider.OPENAI:
            return OpenAIAdapter(config)
        if config.provider is LLMProvider.GEMINI:
            return GeminiAdapter(config)
        if config.provider is LLMProvider.DEEPSEEK:
            return DeepSeekAdapter(config)
        raise LLMConfigurationError(
            f"Unsupported provider: {config.provider.value}"
        )
