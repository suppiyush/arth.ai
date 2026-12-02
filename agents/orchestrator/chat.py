"""Chat protocol delivery at the orchestrator boundary."""

from datetime import datetime, timezone

from uagents import Context, Model
from uagents_core.contrib.protocols.chat import ChatAcknowledgement, ChatMessage, MetadataContent, TextContent
from uagents_core.types import DeliveryStatus

from agents.orchestrator import handler


def _reply_kind(reply: Model) -> str:
    if isinstance(reply, ChatMessage):
        for part in reply.content:
            if isinstance(part, MetadataContent) and "card_kind" in part.metadata:
                return part.metadata["card_kind"]
        return "text"
    return type(reply).__name__


async def handle_chat(ctx: Context, sender: str, msg: ChatMessage, io: handler.IO) -> None:
    msg_id = str(msg.msg_id)
    ctx.logger.info("chat msg_id=%s received", msg_id)

    async def send(message: Model, kind: str) -> None:
        ctx.logger.info("chat msg_id=%s sending kind=%s", msg_id, kind)
        try:
            result = await ctx.send(sender, message)
        except Exception as exc:
            ctx.logger.warning("chat msg_id=%s send_error kind=%s error=%s", msg_id, kind, type(exc).__name__)
            raise
        log = ctx.logger.warning if result.status == DeliveryStatus.FAILED else ctx.logger.info
        log("chat msg_id=%s send_result kind=%s status=%s", msg_id, kind, result.status.value)

    await send(ChatAcknowledgement(timestamp=datetime.now(timezone.utc), acknowledged_msg_id=msg.msg_id), "ack")
    text = "\n".join(c.text for c in msg.content if isinstance(c, TextContent))
    try:
        replies = await handler.respond(sender, msg_id, text, io)
    except Exception as exc:
        ctx.logger.warning("chat msg_id=%s handler_error error=%s", msg_id, type(exc).__name__)
        raise
    ctx.logger.info("chat msg_id=%s replies_ready count=%d", msg_id, len(replies))
    for reply in replies:
        await send(reply, _reply_kind(reply))
