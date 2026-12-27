"""The node of the owner. There is one, chosen at installation, and no fallback to another.

The sample AI (``sample.py``) is no node: ``sample_scope`` decides when it may be used.
"""

from filamentry.ai.contracts import ProviderKind
from filamentry.ai.providers.base import AiProvider, NotConfigured
from filamentry.ai.providers.fake import FakeProvider
from filamentry.ai.providers.openai_compatible import OpenAiCompatibleProvider
from filamentry.core.settings import get_settings


def _is_test_node() -> bool:
    """``fake`` stands in for a node in tests only. Anywhere else it counts as not set up, so its
    guesses can never be taken for an answer."""
    settings = get_settings()

    return (
        ProviderKind(settings.ai_provider) is ProviderKind.FAKE and settings.environment == "test"
    )


def is_node_set_up() -> bool:
    """Whether an address was given at installation. It says nothing about reaching it."""
    settings = get_settings()
    has_address = (
        ProviderKind(settings.ai_provider) is ProviderKind.OPENAI_COMPATIBLE
        and settings.ai_base_url
    )

    return bool(has_address) or _is_test_node()


def get_provider() -> AiProvider:
    """Raises ``NotConfigured`` when no node was set up."""
    if not is_node_set_up():
        raise NotConfigured("AI is not set up.")

    return FakeProvider() if _is_test_node() else OpenAiCompatibleProvider(get_settings())
