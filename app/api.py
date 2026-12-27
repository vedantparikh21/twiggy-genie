"""The Twiggy Commerce REST API."""
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Query, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from . import accounts, auth, config, contract, group, moves, orders, schemas, search
from .db import Session, User

router = APIRouter(prefix="/api")
_hits: dict[str, deque] = defaultdict(deque)


def limit(per_minute: int, per_user: bool = False):
    """A small in-memory brake on password guessing, token spam and model use.

    By address before login; by user after it, because one campus shares one address. The address is
    the first X-Forwarded-For entry: behind Render the last one is Render's own proxy. A visitor can fake
    it to dodge this brake, which is better than strangers sharing one quota."""
    def check(request: Request, session: str | None = Cookie(None)):
        forwarded = request.headers.get("x-forwarded-for", "")
        who = forwarded.split(",")[0].strip() or (request.client.host if request.client else "?")
        if per_user:
            who = auth.bearer(request.headers.get("authorization")) or session or who
        window = _hits[f"{request.url.path}:{who}"]
        now = time.monotonic()
        while window and now - window[0] > 60:
            window.popleft()
        if len(window) >= per_minute:
            raise HTTPException(429, "Too many requests. Wait a minute.")
        window.append(now)
        if len(_hits) > 5000:  # forget the idle ones instead of growing for ever
            for key in [k for k, w in _hits.items() if not w or now - w[-1] > 60]:
                del _hits[key]
    return Depends(check)


def current_token(bearer: HTTPAuthorizationCredentials | None = Depends(HTTPBearer(auto_error=False)),
                  session: str | None = Cookie(None)) -> str | None:
    """A bearer token (also the Authorize button in /docs) or the website's cookie."""
    return bearer.credentials if bearer else session


def current_user(token: str | None = Depends(current_token)) -> User:
    user = auth.user_for_token(token)
    if user is None:
        raise HTTPException(401, "Log in first.")
    return user


def logged_in_user(token: str | None = Depends(current_token), user: User = Depends(current_user)) -> User:
    """For changes an outside assistant must never make: address, allergies, new tokens."""
    if auth.user_for_token(token, kind="session") is None:
        raise HTTPException(403, "An assistant's token cannot do this. Log in on the website.")
    return user


class Credentials(BaseModel):
    email: str = Field(pattern=r"^[^@\s\x00]+@[^@\s\x00]+\.[^@\s\x00]+$", max_length=200)
    password: str = Field(min_length=8, max_length=200, pattern=r"^[^\x00]*$")


class Signup(Credentials):
    profile: accounts.Profile


class CartItem(BaseModel):
    model_config = {"extra": "forbid"}  # a misspelt allergy field must be an error, not silence
    dish_id: accounts.Word
    quantity: int = 1
    mode: str = "add"
    replace_cart: bool = False
    exclude_allergens: accounts.Allergens = []


class PreviewIn(BaseModel):
    model_config = {"extra": "forbid"}
    max_total: int | None = None
    max_eta_minutes: int | None = None
    exclude_allergens: accounts.Allergens = []
    approved_total: int | None = None


class PlaceIn(BaseModel):
    confirmation_id: accounts.Word


def _start_session(response: Response, user: User) -> dict:
    token = auth.issue_token(user.id, "session")
    response.set_cookie("session", token, httponly=True, samesite="lax",
                        secure=config.COOKIE_SECURE, max_age=7 * 24 * 3600)
    return _profile(user)


def _profile(user: User) -> dict:
    return {k: getattr(user, k) for k in ("email", "name", "diet", "allergens", "untracked_allergens", "taste", "budget", "city", "address",
                                         "lat", "lng", "is_eval")}


@router.head("/health", include_in_schema=False)
@router.get("/health")
async def health():
    """For uptime monitors. Async and without the database, so a slow database cannot make it fail."""
    return {"ok": True}


@router.post("/signup", status_code=201, dependencies=[limit(10)])
def signup(body: Signup, response: Response):
    try:
        user = accounts.create_user(body.profile, email=body.email.lower(),
                                    password_hash=auth.hash_password(body.password))
    except IntegrityError:
        raise HTTPException(409, "That email is already registered.")
    return _start_session(response, user)


@router.post("/login", dependencies=[limit(10)])
def login(body: Credentials, response: Response):
    with Session() as s:
        user = s.scalar(select(User).where(User.email == body.email.lower()))
    if user is None or not auth.verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Wrong email or password.")
    return _start_session(response, user)


@router.post("/guest", status_code=201, dependencies=[limit(20)])
def guest(body: accounts.Profile, response: Response):
    """Try Genie without signing up. Like test users, guests see a fixed 8 PM clock."""
    return _start_session(response, accounts.create_user(body, is_eval=True))


@router.post("/logout")
def logout(response: Response, session: str | None = Cookie(None)):
    if session:
        auth.revoke_token(session)
    response.delete_cookie("session")
    return {"ok": True}


@router.get("/profile")
def get_profile(user: User = Depends(current_user)):
    return _profile(user)


@router.put("/profile")
def put_profile(body: accounts.Profile, user: User = Depends(logged_in_user)):
    if user.email in config.DEMO_LOGINS:
        raise HTTPException(403, "This test login is shared, so its profile stays as the README says. Try as guest or sign up to choose your own.")
    cart = orders.view_cart(user)
    saved = accounts.update_profile(user.id, body)
    if saved.city != user.city:  # nothing in the old cart can be delivered here
        return _profile(saved) | {"moved": moves.moved(user, saved, cart)}
    return _profile(saved)


@router.post("/mcp-token", dependencies=[limit(10)])
def mcp_token(user: User = Depends(logged_in_user)):
    """A token for connecting an outside assistant to this account."""
    return {"token": auth.issue_token(user.id, "mcp")}


@router.post("/eval/token", dependencies=[limit(120)])
def eval_token(body: accounts.Profile):
    """Required by the contest: a fresh user with this profile, and its token."""
    user = accounts.create_user(body, is_eval=True)
    return {"token": auth.issue_token(user.id, "mcp")}


@router.get("/restaurants", response_model=schemas.SearchOut)
def restaurants(user: User = Depends(current_user), query: str | None = None, cuisine: str | None = None,
                veg_only: bool = False, max_price: int | None = None, min_rating: float | None = None,
                max_eta_minutes: int | None = None, min_spice: int | None = None, max_spice: int | None = None,
                exclude_allergens: list[accounts.Word] = Query([], max_length=20), sort_by: str = "rating", limit: int = 5):
    return search.search(user, query=query, cuisine=cuisine, veg_only=veg_only, max_price=max_price,
                         min_rating=min_rating, max_eta_minutes=max_eta_minutes,
                         min_spice=min_spice, max_spice=max_spice, exclude_allergens=exclude_allergens,
                         sort_by=sort_by, limit=limit)


@router.get("/restaurants/{restaurant_id}/menu", response_model=schemas.MenuOut)
def get_menu(restaurant_id: str, user: User = Depends(current_user)):
    result = search.menu(user, restaurant_id)
    if result is None:
        raise HTTPException(404, "No such restaurant.")
    return result


@router.get("/cart", response_model=schemas.CartOut)
def get_cart(user: User = Depends(current_user)):
    return orders.view_cart(user)


@router.post("/cart/items", response_model=schemas.CartOut)
def cart_items(body: CartItem, user: User = Depends(current_user)):
    cart = orders.add_to_cart(user, **body.model_dump())
    if cart.applied_rules.for_friend and body.quantity == 0:
        contract.end_friend_order(user)
        return orders.view_cart(user)
    return cart


@router.post("/group", dependencies=[limit(20)])
def start_group(user: User = Depends(logged_in_user)):
    """A link for friends to add their own dishes to this cart. Only a person can open one, never an assistant."""
    return group.start(user)


@router.get("/group")
def group_status(user: User = Depends(logged_in_user)):
    return group.status(user) | {"cart": orders.view_cart(user)}


@router.delete("/group", response_model=schemas.CartOut)
def stop_group(user: User = Depends(logged_in_user)):
    group.stop(user)
    return orders.view_cart(user)


@router.delete("/group/friends/{number}", response_model=schemas.CartOut)
def remove_friend(number: int, user: User = Depends(logged_in_user)):
    group.remove(user, number)
    return orders.view_cart(user)


# The friend's side needs no account: the secret link lets them in, and their own key opens only their own dishes.
@router.get("/join/{code}")
def see_group(code: accounts.Word, x_friend_key: accounts.Word | None = Header(None)):
    return group.see(code, x_friend_key)


@router.post("/join/{code}", status_code=201, dependencies=[limit(20)])
def join_group(code: accounts.Word, body: group.Friend):
    return group.join(code, body)


@router.post("/join/{code}/items", dependencies=[limit(90, per_user=True)])
def pick_dish(code: accounts.Word, body: group.Pick, x_friend_key: accounts.Word | None = Header(None)):
    return group.pick(code, x_friend_key, body)


@router.post("/orders/preview", response_model=schemas.PreviewOut)
def preview(body: PreviewIn, user: User = Depends(current_user)):
    return orders.preview_order(user, **body.model_dump())


@router.post("/orders", response_model=schemas.OrderOut, status_code=201)
def place(body: PlaceIn, user: User = Depends(current_user)):
    return orders.place_order(user, body.confirmation_id)


@router.get("/orders", response_model=list[schemas.OrderOut])
def history(user: User = Depends(current_user)):
    return orders.list_orders(user)


@router.get("/orders/{order_id}", response_model=schemas.OrderOut)
def track(order_id: accounts.Word, user: User = Depends(current_user)):
    return orders.track_order(user, order_id)


@router.post("/orders/{order_id}/cancel", response_model=schemas.OrderOut)
def cancel(order_id: accounts.Word, user: User = Depends(current_user)):
    return orders.cancel_order(user, order_id)
