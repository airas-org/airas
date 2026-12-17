"""
LiteLLM Client for unified LLM interface.

Supported providers and models:
- Providers: https://docs.litellm.ai/docs/providers
- All models: https://models.litellm.ai/

To view available models in your environment, run:
    uv run python -m airas.infra.litellm_client
"""

import json
import logging
import math
import os
from collections.abc import Callable
from functools import lru_cache
from typing import Any

import litellm
from litellm import get_valid_models

from airas.core.types.llm_provider import LLMProvider
from airas.infra.llm_provider_resolver import (
    RIKYU_BASE_URL_ENV,
    RIKYU_DEFAULT_BASE_URL,
    RIKYU_KEY_ENV,
    detect_available_providers,
    infer_provider,
)
from airas.infra.retry_policy import make_llm_retry_policy

logger = logging.getLogger(__name__)

_LLM_RETRY = make_llm_retry_policy()

PROVIDER_REQUIRED_ENV_VARS: dict[LLMProvider, list[str]] = {
    LLMProvider.GOOGLE: ["GEMINI_API_KEY"],
    LLMProvider.VERTEX_AI: ["VERTEX_PROJECT", "VERTEX_LOCATION"],
    LLMProvider.OPENAI: ["OPENAI_API_KEY"],
    LLMProvider.ANTHROPIC: ["ANTHROPIC_API_KEY"],
    LLMProvider.OPENROUTER: ["OPENROUTER_API_KEY"],
    LLMProvider.BEDROCK: ["AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"],
    LLMProvider.AZURE: ["AZURE_API_KEY", "AZURE_API_BASE"],
    LLMProvider.VERCEL_AI_GATEWAY: ["VERCEL_AI_GATEWAY_API_KEY"],
    # Only the key: the base URL has a default (RIKYU_DEFAULT_BASE_URL), so
    # the endpoint counts as configured once its key is present.
    LLMProvider.RIKYU: ["RIKYU_API_KEY"],
}

# litellm has no provider for Rikyu, so "rikyu/kimi-k3" is rewritten onto
# litellm's generic OpenAI-compatible route and paired with an explicit
# api_base. `openai/` is deliberately not used: with no key passed it silently
# falls back to OPENAI_API_KEY, which would send one vendor's credential to
# another's host.
LITELLM_OPENAI_COMPATIBLE_PREFIX = "hosted_vllm/"

# litellm's own 600s default is too short for the reasoning models served over
# the Rikyu endpoint. Measured on `rikyu/kimi-k3`: a single call spent ~194s
# emitting its reasoning trace before the first answer token and ~284s in
# total, and that was for a prompt far smaller than the ones the generation
# subgraphs send. Queueing on the shared endpoint has separately been observed
# to add ~2min before the first token. Below this bound the call is killed
# mid-reasoning and the work is simply lost, so the default is generous;
# set AIRAS_LLM_TIMEOUT (seconds) to tighten or loosen it per deployment.
LLM_TIMEOUT_ENV = "AIRAS_LLM_TIMEOUT"
DEFAULT_LLM_TIMEOUT_SECONDS = 1800.0

# TODO: Define LLMParams


def resolve_llm_timeout() -> float:
    """Seconds to allow one LLM call, from AIRAS_LLM_TIMEOUT or the default."""
    raw = os.getenv(LLM_TIMEOUT_ENV, "").strip()
    if not raw:
        return DEFAULT_LLM_TIMEOUT_SECONDS
    try:
        timeout = float(raw)
    except ValueError:
        logger.warning(
            f"{LLM_TIMEOUT_ENV}={raw!r} is not a number; "
            f"using {DEFAULT_LLM_TIMEOUT_SECONDS}s."
        )
        return DEFAULT_LLM_TIMEOUT_SECONDS
    # float() accepts "inf" and "nan", and both slip past a `<= 0` test:
    # inf disables the timeout the caller asked for, and nan makes every
    # comparison false further down. Neither is what someone setting this
    # variable meant, so treat them like any other unusable value.
    if not math.isfinite(timeout) or timeout <= 0:
        logger.warning(
            f"{LLM_TIMEOUT_ENV}={raw!r} must be a positive, finite number of "
            f"seconds; using {DEFAULT_LLM_TIMEOUT_SECONDS}s."
        )
        return DEFAULT_LLM_TIMEOUT_SECONDS
    return timeout


def _set_output_token_limit(
    litellm_kwargs: dict[str, Any], llm_name: str, max_output_tokens: int
) -> str:
    # OpenAI は gpt-6 系で max_tokens を拒む（max_completion_tokens のみ受ける）。litellm 1.84 は o 系と gpt-5 系しか置き換えないので、OpenAI 向けはここで選ぶ
    # 呼び出し側が別名で渡していても片方だけ送る。OpenAI は max_tokens が並んでいるだけで拒む
    litellm_kwargs.pop("max_tokens", None)
    litellm_kwargs.pop("max_completion_tokens", None)
    if infer_provider(llm_name) is LLMProvider.OPENAI:
        name = "max_completion_tokens"
    else:
        name = "max_tokens"
    litellm_kwargs[name] = max_output_tokens
    return name


class LiteLLMClient:
    def __init__(
        self,
        get_api_key: Callable[[str], str | None] | None = None,
        available_providers: set[LLMProvider] | None = None,
    ) -> None:
        self._get_api_key = get_api_key or (lambda _: None)
        self._available_providers = (
            available_providers
            if available_providers is not None
            else detect_available_providers(PROVIDER_REQUIRED_ENV_VARS)
        )
        litellm.drop_params = True
        if logger.isEnabledFor(logging.DEBUG):
            os.environ["LITELLM_LOG"] = "DEBUG"

    def _resolve_call_target(self, llm_name: str) -> tuple[str, dict[str, Any]]:
        """Map an airas model name to litellm's model name + connection kwargs.

        Every model litellm already knows how to route passes through
        untouched. Rikyu models carry a provider name litellm has never heard
        of, so the route and the host have to be supplied here.
        """
        api_key = self._get_api_key(llm_name)
        if infer_provider(llm_name) is not LLMProvider.RIKYU:
            return llm_name, {"api_key": api_key}

        model_id = llm_name.removeprefix(f"{LLMProvider.RIKYU.value}/")
        api_base = os.getenv(RIKYU_BASE_URL_ENV, "").strip() or RIKYU_DEFAULT_BASE_URL
        return LITELLM_OPENAI_COMPATIBLE_PREFIX + model_id, {
            # Self-hosted callers build the client without a key resolver, so
            # read the env directly rather than sending an unauthenticated
            # request that the endpoint would reject.
            "api_key": api_key or os.getenv(RIKYU_KEY_ENV) or None,
            "api_base": api_base.rstrip("/"),
        }

    @_LLM_RETRY
    async def generate(
        self,
        message: str,
        llm_name: str,
        params: dict[str, Any] | None = None,
        web_search: bool = False,
        system_message: str | None = None,
    ) -> str:
        litellm_kwargs = params.copy() if params else {}
        # provider_type is a frontend-only discriminator (which params fields to render for
        # the selected provider); it is not a real litellm/provider completion kwarg. Most
        # providers silently ignore it, but OpenAI's API rejects unknown top-level parameters.
        litellm_kwargs.pop("provider_type", None)
        # setdefault so an explicit per-call timeout in `params` still wins.
        litellm_kwargs.setdefault("timeout", resolve_llm_timeout())
        messages = [{"role": "user", "content": message}]
        if system_message is not None:
            messages.insert(0, {"role": "system", "content": system_message})

        if web_search:
            litellm_kwargs["tools"] = [{"type": "web_search"}]

        try:
            model_info = self.get_model_info(llm_name)
            max_output_tokens = model_info.get("max_output_tokens", 4096)
            limit_param = _set_output_token_limit(
                litellm_kwargs, llm_name, max_output_tokens
            )

            logger.info(
                f"Generating with model={llm_name}, web_search={web_search}, "
                f"{limit_param}={max_output_tokens}, params={litellm_kwargs}"
            )
        except Exception as e:
            logger.warning(
                f"Failed to get model info for {llm_name}: {e}. "
                "Proceeding without max_tokens limit."
            )

        model, connection = self._resolve_call_target(llm_name)

        try:
            response = await litellm.acompletion(
                model=model,
                messages=messages,
                **connection,
                **litellm_kwargs,
            )
            content = response.choices[0].message.content

            if content is None:
                logger.warning(f"Empty response from model {llm_name}")
                return ""

            return content

        except Exception as e:
            logger.error(
                f"Error generating with litellm for model {llm_name}: {e}",
                exc_info=True,
            )
            raise

    @staticmethod
    def supports_structured_output(llm_name: str) -> bool:
        """Whether ``llm_name`` can honor a ``response_format`` JSON schema.

        Backed by litellm's model catalog. A model absent from the catalog
        (e.g. a just-released model litellm has not indexed yet) is treated
        as capable, so external model selection is not blocked by catalog
        lag — only models litellm *knows* cannot do structured output are
        rejected. The real API call surfaces any remaining incompatibility.
        """
        try:
            # Use the lru_cache'd wrapper to avoid re-fetching the catalog
            # entry on every structured_output() call.
            LiteLLMClient.get_model_info(llm_name)
        except Exception:
            # Unknown to the catalog: don't block; let the API call decide.
            return True
        try:
            return bool(litellm.supports_response_schema(model=llm_name))
        except Exception:
            return True

    @_LLM_RETRY
    async def structured_output(
        self,
        llm_name: str,
        message: str,
        data_model,
        params: dict[str, Any] | None = None,
        web_search: bool = False,
        system: str | None = None,
    ) -> Any:
        # Fail fast (before any API call) when the selected model cannot
        # produce structured output, which this path requires. ValueError is
        # not in the retry policy's retryable set, so it propagates at once.
        if not self.supports_structured_output(llm_name):
            raise ValueError(
                f"Model '{llm_name}' does not support structured output "
                "(response_format / JSON schema), which is required here. "
                "Select a model that supports structured output."
            )

        litellm_kwargs = params.copy() if params else {}
        # provider_type is a frontend-only discriminator (which params fields to render for
        # the selected provider); it is not a real litellm/provider completion kwarg. Most
        # providers silently ignore it, but OpenAI's API rejects unknown top-level parameters.
        litellm_kwargs.pop("provider_type", None)
        # setdefault so an explicit per-call timeout in `params` still wins.
        litellm_kwargs.setdefault("timeout", resolve_llm_timeout())
        messages = [{"role": "user", "content": message}]
        if system is not None:
            messages.insert(0, {"role": "system", "content": system})

        if web_search:
            litellm_kwargs["tools"] = [{"type": "web_search"}]

        try:
            model_info = self.get_model_info(llm_name)
            max_output_tokens = model_info.get("max_output_tokens", 4096)
            limit_param = _set_output_token_limit(
                litellm_kwargs, llm_name, max_output_tokens
            )

            logger.info(
                f"Structured output with model={llm_name}, web_search={web_search}, "
                f"schema={data_model.__name__}, {limit_param}={max_output_tokens}"
            )
        except Exception as e:
            logger.warning(
                f"Failed to get model info for {llm_name}: {e}. "
                "Proceeding without max_tokens limit."
            )

        model, connection = self._resolve_call_target(llm_name)

        try:
            response = await litellm.acompletion(
                model=model,
                messages=messages,
                response_format=data_model,
                **connection,
                **litellm_kwargs,
            )

            content = response.choices[0].message.content

            if content is None:
                raise ValueError(f"Empty response from model {llm_name}")

            if isinstance(content, data_model):
                return content

            if isinstance(content, str):
                json_data = json.loads(content)
                return data_model(**json_data)

            return data_model(**content)

        except Exception as e:
            logger.error(
                f"Error generating structured output with litellm for model {llm_name}: {e}",
                exc_info=True,
            )
            raise

    @_LLM_RETRY
    async def embedding(
        self,
        texts: list[str],
        model: str,
    ) -> list[list[float]]:
        # Try to get model info for logging and potential future use
        try:
            model_info = self.get_model_info(model)
            logger.info(
                f"Generating embeddings with model={model} for {len(texts)} texts. model_info={model_info}"
            )
        except Exception as e:
            logger.warning(
                f"Failed to get model info for {model}: {e}. Proceeding without model metadata."
            )

        litellm_model, connection = self._resolve_call_target(model)

        try:
            response = await litellm.aembedding(
                model=litellm_model, input=texts, **connection
            )
            data = getattr(response, "data", None)
            if not data:
                raise ValueError(f"Empty embedding response from model {model}")
            embeddings: list[list[float]] = [item.embedding for item in data]
            return embeddings
        except Exception as e:
            logger.error(
                f"Error generating embeddings with litellm for model {model}: {e}",
                exc_info=True,
            )
            raise

    # https://docs.litellm.ai/docs/set_keys#get_valid_models
    @staticmethod
    def get_valid_models(
        provider: str | None = None, check_provider_endpoint: bool = False
    ) -> list[str]:
        return get_valid_models(
            check_provider_endpoint=check_provider_endpoint,
            custom_llm_provider=provider,
        )

    # https://github.com/BerriAI/litellm/blob/main/model_prices_and_context_window.json
    @staticmethod
    @lru_cache(maxsize=128)
    def get_model_info(model_name: str) -> dict[str, Any]:
        return litellm.get_model_info(model_name)

    @property
    def available_providers(self) -> set[LLMProvider]:
        return self._available_providers


if __name__ == "__main__":
    print("=" * 80)
    print("LiteLLM Supported Models")
    print("=" * 80)
    print("\nOfficial Documentation:")
    print("- Providers: https://docs.litellm.ai/docs/providers")
    print("- All models: https://models.litellm.ai/")
    print("\n" + "=" * 80)

    client = LiteLLMClient()

    print("\nAvailable Providers (based on environment variables):")
    if client.available_providers:
        for provider in sorted(client.available_providers, key=lambda p: p.value):
            print(f"  ✓ {provider.value}")
    else:
        print("  (No providers configured)")

    print("\n" + "=" * 80)
    print("\nFetching models from configured providers...")
    print("=" * 80)

    provider_names = [
        "openai",
        "anthropic",
        "gemini",
        "vertex_ai",
        "bedrock",
        "openrouter",
        "azure",
        "vercel_ai_gateway",
        # litellm's route for OpenAI-compatible endpoints; airas addresses
        # those per endpoint, e.g. "rikyu/<model>".
        "hosted_vllm",
    ]

    for provider_name in provider_names:
        print(f"\n[{provider_name.upper()}]")
        try:
            if models := LiteLLMClient.get_valid_models(provider=provider_name):
                for model in models:
                    print(f"  - {model}")
            else:
                print("  (No models found or not configured)")
        except Exception as e:
            print(f"  Error: {e}")

    print("\n" + "=" * 80)
