import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from uagents_core.contrib.protocols.chat import ChatAcknowledgement
from uagents_core.types import DeliveryStatus, MsgStatus

from agents.orchestrator import chat
from core import cards


def delivery(status):
    return MsgStatus(status=status, detail="private transport details", destination="customer-address", endpoint="")


@pytest.fixture
def mailbox(caplog, monkeypatch):
    logger = logging.getLogger("test.mailbox")
    caplog.set_level(logging.INFO, logger=logger.name)
    ctx = SimpleNamespace(logger=logger, send=AsyncMock())
    respond = AsyncMock()
    monkeypatch.setattr(chat.handler, "respond", respond)
    msg = cards.text_message("Ramesh paid 2100")
    io = object()

    def run():
        asyncio.run(chat.handle_chat(ctx, "customer-address", msg, io))

    return ctx.send, respond, msg, io, run


@pytest.mark.parametrize("status", [DeliveryStatus.SENT, DeliveryStatus.DELIVERED, DeliveryStatus.FAILED])
def test_review_delivery_result(mailbox, caplog, status):
    send, respond, msg, io, run = mailbox
    review = cards.card_message(cards.Card("review", {"title": "Private review"}, "private fallback"))
    respond.return_value = [review]
    send.side_effect = [delivery(DeliveryStatus.DELIVERED), delivery(status)]
    run()

    respond.assert_awaited_once_with("customer-address", str(msg.msg_id), "Ramesh paid 2100", io)
    ack = send.await_args_list[0].args[1]
    assert isinstance(ack, ChatAcknowledgement) and ack.acknowledged_msg_id == msg.msg_id
    assert send.await_args_list[1].args == ("customer-address", review)
    prefix = f"chat msg_id={msg.msg_id} "
    assert caplog.messages == [prefix + event for event in (
        "received", "sending kind=ack", "send_result kind=ack status=delivered",
        "replies_ready count=1", "sending kind=review", f"send_result kind=review status={status.value}",
    )]
    if status == DeliveryStatus.FAILED:
        assert caplog.records[-1].levelno == logging.WARNING


def test_handler_exception_is_correlated_and_propagates(mailbox, caplog):
    send, respond, msg, _, run = mailbox
    send.return_value = delivery(DeliveryStatus.DELIVERED)
    respond.side_effect = ValueError("private handler details")
    with pytest.raises(ValueError, match="private handler details"):
        run()
    assert send.await_count == 1
    assert caplog.messages[-1] == f"chat msg_id={msg.msg_id} handler_error error=ValueError"
    assert "private handler details" not in caplog.text


def test_ack_exception_stops_before_handler(mailbox, caplog):
    send, respond, msg, _, run = mailbox
    send.side_effect = RuntimeError("private transport details")
    with pytest.raises(RuntimeError, match="private transport details"):
        run()
    respond.assert_not_awaited()
    assert caplog.messages[-1] == f"chat msg_id={msg.msg_id} send_error kind=ack error=RuntimeError"
    assert "private transport details" not in caplog.text


def test_failed_ack_status_still_allows_empty_response(mailbox, caplog):
    send, respond, msg, _, run = mailbox
    send.return_value = delivery(DeliveryStatus.FAILED)
    respond.return_value = []
    run()
    assert send.await_count == 1
    assert f"chat msg_id={msg.msg_id} send_result kind=ack status=failed" in caplog.messages
    assert caplog.messages[-1] == f"chat msg_id={msg.msg_id} replies_ready count=0"
