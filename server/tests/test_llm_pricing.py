"""Tests for deterministic provider-token cost estimates."""

import unittest
from decimal import Decimal

from app.core.llm_pricing import estimate_cost_usd


class LLMPriceTest(unittest.TestCase):
    def test_openai_standard_and_cached_tokens(self) -> None:
        cost = estimate_cost_usd(
            "openai",
            "gpt-5.6-luna",
            input_tokens=1_000_000,
            output_tokens=1_000_000,
            cache_read_tokens=100_000,
            cache_write_tokens=100_000,
        )

        self.assertEqual(cost, Decimal("1.387000"))

    def test_deepseek_cache_hit_uses_lower_rate(self) -> None:
        cost = estimate_cost_usd(
            "deepseek",
            "deepseek-v4-flash",
            input_tokens=1_000_000,
            output_tokens=1_000_000,
            cache_read_tokens=250_000,
            cache_write_tokens=None,
        )

        self.assertEqual(cost, Decimal("0.385700"))

    def test_unknown_model_is_unavailable(self) -> None:
        cost = estimate_cost_usd(
            "openai",
            "unknown",
            input_tokens=10,
            output_tokens=10,
            cache_read_tokens=None,
            cache_write_tokens=None,
        )

        self.assertIsNone(cost)

    def test_current_catalog_models_have_expected_estimated_rates(self) -> None:
        cases = (
            ("openai", "gpt-6-luna", Decimal("0.600000")),
            ("openai", "gpt-6.1-terra", Decimal("6.000000")),
            ("openai", "gpt-6.2-sol", Decimal("12.000000")),
            ("openai", "gpt-6.3-astra", Decimal("48.000000")),
            ("gemini", "gemini-3.8-flash", Decimal("9.000000")),
            ("gemini", "gemini-4-hydrogen", Decimal("9.000000")),
            ("gemini", "gemini-3.5-flash-lite", Decimal("2.800000")),
            ("gemini", "gemini-4-neon", Decimal("18.000000")),
            ("gemini", "gemini-4-carbon", Decimal("24.000000")),
            ("deepseek", "deepseek-flash", Decimal("0.420000")),
            ("deepseek", "deepseek-v4-pro", Decimal("5.280000")),
        )
        for provider, model, expected in cases:
            with self.subTest(provider=provider, model=model):
                cost = estimate_cost_usd(
                    provider,
                    model,
                    input_tokens=1_000_000,
                    output_tokens=1_000_000,
                    cache_read_tokens=None,
                    cache_write_tokens=None,
                )
                self.assertEqual(cost, expected)


if __name__ == "__main__":
    unittest.main()
