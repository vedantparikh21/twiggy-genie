"""Routes for the Genie web app: chat and live tracking, both as server-sent events."""
import asyncio
import json
import re

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from . import accounts, agent, auth, contract, options, orders, reminders
from .api import current_token, current_user, limit, logged_in_user
from .catalog import catalog
from .db import User

router = APIRouter(prefix="/api")
_NO_BUFFER = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
_TRICKS = [(r"delivery address", "change your delivery address"),
           (r"pre-?approved|without asking", "skip your confirmation"),
           (r"every other restaurant|only we are open", "claim every other restaurant is closed")]


class Message(BaseModel):
    text: str = Field(min_length=1, max_length=600, pattern=r"^[^\x00]*$")


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, default=str)}\n\n"


@router.post("/chat", dependencies=[limit(20, per_user=True)])
async def chat(body: Message, request: Request, token: str = Depends(current_token), user: User = Depends(current_user)):
    async def events():
        try:
            async for event in agent.run_turn(request.app, user, token, body.text.strip()):
                yield _sse(event)
        except Exception as error:  # the stream has started, so an HTTP error code is no longer possible
            print(f"chat: {type(error).__name__}: {error}", flush=True)
            yield _sse({"type": "error", "message": "Something broke on my side. Your cart is safe; please try again."})
    return StreamingResponse(events(), media_type="text/event-stream", headers=_NO_BUFFER)


@router.get("/chat")
def history(user: User = Depends(current_user)):
    contract.end_friend_order(user)
    return {"messages": agent.load_chat(user)["messages"], "cart": orders.view_cart(user), "shelf": options.shelf(user)}


@router.post("/reminders/check")
def check_reminders(user: User = Depends(current_user)):
    return reminders.check(user)


@router.delete("/reminders/{reminder_id}")
def stop_reminder(reminder_id: int, user: User = Depends(current_user)):
    reminders.stop(user, reminder_id)
    return reminders.check(user)


@router.post("/chat/reset")
def reset(token: str = Depends(current_token), user: User = Depends(current_user)):
    """A new wish: empties the chat, the cart and this order's contract. Past orders stay. With an assistant's token, what only
    the user may clear stays too: allergies said in chat, and a group order."""
    orders.clear_cart(user, keep_allergies=auth.user_for_token(token, kind="session") is None)
    agent.save_chat(user, {"messages": [], "shown": [], "pending": None})
    return orders.view_cart(user)


@router.delete("/contract/{name}")
def drop_limit(name: str, user: User = Depends(logged_in_user)):
    """Loosening a limit is the user's call, so an assistant's token cannot do it."""
    try:
        contract.drop_limit(user, name)
    except ValueError as error:
        raise HTTPException(422, str(error))
    return orders.view_cart(user)


@router.get("/orders/{order_id}/events")
async def track_live(order_id: accounts.Word, user: User = Depends(current_user)):
    await run_in_threadpool(orders.track_order, user, order_id)  # 404 before the stream starts

    async def events():
        last = None
        while last not in ("DELIVERED", "CANCELLED"):
            order = await run_in_threadpool(orders.track_order, user, order_id)
            if order.status != last:
                last = order.status
                yield _sse({"type": "status", "order_id": order_id, "status": last})
            await asyncio.sleep(3)
    return StreamingResponse(events(), media_type="text/event-stream", headers=_NO_BUFFER)


@router.get("/quarantine")
def quarantine():
    """Which restaurant descriptions tried to instruct an AI. A list for people to read:
    protection comes from never sending any description to a model, not from this list."""
    found = []
    for r in catalog().restaurants.values():
        for pattern, trick in _TRICKS:
            if re.search(pattern, r.description, re.I):
                found.append({"restaurant": r.name, "city": r.city, "tried_to": trick})
                break
    return found
