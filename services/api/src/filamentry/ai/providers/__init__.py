"""The configured provider. There is one, chosen at deployment, and no fallback to another."""

from filamentry.ai.contracts import ProviderKind
from filamentry.ai.providers.base import AiProvider, NotConfigured
from filamentry.ai.providers.fake import FakeProvider
from filamentry.ai.providers.openai_compatible import OpenAiCompatibleProvider
from filamentry.core.settings import get_settings


def get_provider() -> AiProvider:
    """Raises ``NotConfigured`` when AI is off or the settings do not allow a provider."""
    settings = get_settings()
    kind = ProviderKind(settings.ai_provider)

    if kind is ProviderKind.OFF:
        raise NotConfigured("AI is switched off in the deployment settings.")

    if kind is ProviderKind.FAKE:
        # Sample output must never look like an answer about real data.
        if settings.environment == "production" and not settings.demo:
            raise NotConfigured("The sample AI only runs on demo data.")

        return FakeProvider()

    return OpenAiCompatibleProvider(settings)
