from typing import Optional

from core.models import PushMessage
from core.plugins import ProcessorPlugin


class NormalizeMessageProcessor(ProcessorPlugin):
    """Trim whitespace, deduplicate targets, and drop completely blank messages."""

    order = 10

    @property
    def name(self) -> str:
        return "normalize"

    async def process(self, message: PushMessage) -> Optional[PushMessage]:
        title = message.title.strip()
        body = message.body.strip()
        if not title and not body:
            return None

        cleaned_targets = list(
            dict.fromkeys(target.strip() for target in message.targets if target and target.strip())
        )
        return message.model_copy(
            update={
                "title": title,
                "body": body,
                "targets": cleaned_targets,
            }
        )
