"""Client-facing LLM provider and model presets."""

from app.schemas.llm import (
    LLMConfigPreset,
    LLMModelOption,
    LLMProvider,
    LLMProviderOption,
    LLMProvidersResponse,
)


def _provider(
    provider: LLMProvider,
    display_name: str,
    default_model: str,
    models: tuple[tuple[str, str], ...],
    *,
    allow_custom_model: bool = True,
) -> LLMProviderOption:
    return LLMProviderOption(
        provider=provider,
        display_name=display_name,
        default_model=default_model,
        allow_custom_model=allow_custom_model,
        models=[
            LLMModelOption(
                model=model,
                display_name=model_name,
                config=LLMConfigPreset(provider=provider, model=model),
            )
            for model, model_name in models
        ],
    )


LLM_PROVIDER_CATALOG = LLMProvidersResponse(
    providers=[
        _provider(
            LLMProvider.MOCK,
            "Mock",
            "mock-echo",
            (("mock-echo", "Mock Echo"),),
            allow_custom_model=False,
        ),
        _provider(
            LLMProvider.OPENAI,
            "OpenAI",
            "gpt-6-luna",
            (
                ("gpt-6-luna", "GPT-6 Luna"),
                ("gpt-6.1-terra", "GPT-6.1 Terra"),
                ("gpt-6.2-sol", "GPT-6.2 Sol"),
                ("gpt-6.3-astra", "GPT-6.3 Astra"),
            ),
        ),
        _provider(
            LLMProvider.GEMINI,
            "Gemini",
            "gemini-3.8-flash",
            (
                ("gemini-3.8-flash", "Gemini 3.8 Flash (Free Tier)"),
                ("gemini-4-hydrogen", "Gemini 4 Hydrogen (Free Tier)"),
                ("gemini-3.5-flash-lite", "Gemini 3.5 Flash-Lite (Free Tier)"),
                ("gemini-4-neon", "Gemini 4 Neon (Paid)"),
                ("gemini-4-carbon", "Gemini 4 Carbon (Paid)"),
            ),
        ),
        _provider(
            LLMProvider.DEEPSEEK,
            "DeepSeek",
            "deepseek-flash",
            (
                ("deepseek-flash", "DeepSeek Flash (V4.1)"),
                ("deepseek-v4-pro", "DeepSeek V4 Pro"),
            ),
        ),
    ]
)
