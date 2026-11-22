"""Synthetic shop benchmark: Login, Search and Cart with switchable seeded defects.

Everything is in memory and synthetic. Checkout never purchases anything.
The admin app (reset) is served on a separate port that is never in a worker's scope.
"""

import os
import secrets
from dataclasses import dataclass, field
from html import escape
from urllib.parse import parse_qs

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from starlette.responses import Response

from benchmark.shop.defects import DEFECTS

USERNAME = "qa-user"
PASSWORD = "demo-password"  # synthetic, public fixture credential
DISCOUNT_CODE = "SAVE10"
_COOKIE = "sid"


@dataclass(frozen=True)
class Product:
    id: str
    name: str
    cents: int


PRODUCTS: tuple[Product, ...] = (
    Product("mug-ceramic", "Ceramic Mug", 1200),
    Product("mug-travel", "Travel Mug", 1500),
    Product("tee-cotton", "Cotton Tee", 2000),
    Product("tee-graphic", "Graphic Tee", 2200),
    Product("tote-canvas", "Canvas Tote", 1800),
    Product("notebook", "Notebook", 650),
    Product("lamp-desk", "Desk Lamp", 3500),
    Product("bottle-water", "Water Bottle", 1400),
)
_BY_ID = {p.id: p for p in PRODUCTS}


@dataclass
class Session:
    user: str | None = None
    cart: dict[str, int] = field(default_factory=dict)  # insertion order is display order
    discount: bool = False
    flash: str | None = None


@dataclass
class ShopState:
    sessions: dict[str, Session] = field(default_factory=dict)

    def reset(self) -> dict[str, int]:
        self.sessions.clear()
        return {"carts": 0, "sessions": 0}


@dataclass(frozen=True)
class Benchmark:
    app: FastAPI
    admin: FastAPI
    state: ShopState
    defects: frozenset[str]


def money(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    return f"{sign}${abs(cents) // 100}.{abs(cents) % 100:02d}"


async def _form(request: Request) -> dict[str, str]:
    # URL-encoded forms only; avoids a multipart dependency for a synthetic site.
    fields = parse_qs((await request.body()).decode("utf-8", "replace"), keep_blank_values=True)
    return {key: values[0] for key, values in fields.items()}


def create_shop(defects: frozenset[str] = frozenset()) -> Benchmark:
    unknown = defects - DEFECTS.keys()
    if unknown:
        raise ValueError(f"unknown defects: {sorted(unknown)}")
    state = ShopState()
    app = FastAPI(title="QA shop benchmark", docs_url=None, redoc_url=None, openapi_url=None)
    on = defects.__contains__

    def session_for(request: Request) -> tuple[str, Session]:
        sid = request.cookies.get(_COOKIE)
        if sid and sid in state.sessions:
            return sid, state.sessions[sid]
        sid = secrets.token_hex(16)
        state.sessions[sid] = Session()
        return sid, state.sessions[sid]

    def respond(response: Response, sid: str) -> Response:
        response.set_cookie(_COOKIE, sid, httponly=True, samesite="lax")
        return response

    def page(sid: str, session: Session, title: str, body: str, *, status: int = 200) -> Response:
        count = sum(session.cart.values())
        account = (
            '<a href="/account">Account</a>' if session.user else '<a href="/login">Log in</a>'
        )
        flash = f'<p role="alert">{escape(session.flash)}</p>' if session.flash else ""
        session.flash = None
        html = f"""<!doctype html><html lang="en"><title>{escape(title)} · QA Shop</title>
<nav><a href="/">Home</a> <a href="/search">Search</a> <a href="/cart">Cart</a> {account}</nav>
<p id="cart-count">Items: {count}</p>
<main><h1>{escape(title)}</h1>{flash}{body}</main></html>"""
        return respond(HTMLResponse(html, status_code=status), sid)

    def redirect(sid: str, location: str) -> Response:
        return respond(RedirectResponse(location, status_code=303), sid)

    def forget_cart_if_defective(session: Session) -> None:
        if on("cart.not_persisted"):
            session.cart.clear()
            session.discount = False

    @app.get("/")
    def home(request: Request) -> Response:
        sid, session = session_for(request)
        forget_cart_if_defective(session)
        items = "".join(f"<li>{escape(p.name)} {money(p.cents)}</li>" for p in PRODUCTS)
        return page(sid, session, "QA Shop", f"<p>Synthetic test store.</p><ul>{items}</ul>")

    @app.get("/login")
    def login_form(request: Request) -> Response:
        sid, session = session_for(request)
        forget_cart_if_defective(session)
        return page(sid, session, "Log in", _LOGIN_FORM)

    @app.post("/login")
    async def login(request: Request) -> Response:
        sid, session = session_for(request)
        form = await _form(request)
        username, password = form.get("username", ""), form.get("password", "")
        valid = username == USERNAME and password == PASSWORD
        if on("login.valid_rejected"):
            valid = False
        if on("login.wrong_password_accepted") and username == USERNAME:
            valid = True
        if not valid:
            session.flash = "Invalid username or password"
            return page(sid, session, "Log in", _LOGIN_FORM)
        session.user = USERNAME
        return redirect(sid, "/account")

    @app.get("/account")
    def account(request: Request) -> Response:
        sid, session = session_for(request)
        if session.user is None:
            return redirect(sid, "/login")
        forget_cart_if_defective(session)
        body = (
            f"<p>Signed in as {escape(session.user)}</p>"
            '<form method="post" action="/logout"><button type="submit">Log out</button></form>'
        )
        return page(sid, session, "Account", body)

    @app.post("/logout")
    def logout(request: Request) -> Response:
        sid, session = session_for(request)
        if not on("login.logout_keeps_session"):
            session.user = None
        return redirect(sid, "/")

    @app.get("/search")
    def search(request: Request) -> Response:
        sid, session = session_for(request)
        forget_cart_if_defective(session)
        query = request.query_params.get("q")
        form = (
            '<form method="get" action="/search" role="search">'
            f'<label>Search products <input name="q" value="{escape(query or "")}"></label>'
            '<button type="submit">Search</button></form>'
        )
        if query is None:
            return page(sid, session, "Search", form)
        term = query.strip()
        if not term:
            if on("search.empty_query_error"):
                return respond(PlainTextResponse("Internal Server Error", status_code=500), sid)
            session.flash = "Enter a search term"
            return page(sid, session, "Search", form)
        if on("search.case_sensitive"):
            matches = [p for p in PRODUCTS if term in p.name]
        else:
            matches = [p for p in PRODUCTS if term.lower() in p.name.lower()]
        if on("search.drops_last_result") and matches:
            matches = matches[:-1]
        if not matches:
            if on("search.no_results_message_missing"):
                return page(sid, session, "Search", form)
            summary = f'<p role="status">No products found for "{escape(term)}"</p>'
            return page(sid, session, "Search", form + summary)
        noun = "result" if len(matches) == 1 else "results"
        rows = "".join(
            f"<li>{escape(p.name)} {money(p.cents)}"
            '<form method="post" action="/cart/add">'
            f'<input type="hidden" name="product" value="{p.id}">'
            f'<button type="submit" aria-label="Add {escape(p.name)}">Add to cart</button>'
            "</form></li>"
            for p in matches
        )
        summary = f'<p role="status">{len(matches)} {noun} for "{escape(term)}"</p>'
        return page(sid, session, "Search", f'{form}{summary}<ul aria-label="Results">{rows}</ul>')

    @app.post("/cart/add")
    async def cart_add(request: Request) -> Response:
        sid, session = session_for(request)
        product = (await _form(request)).get("product", "")
        if product in _BY_ID:
            session.cart[product] = session.cart.get(product, 0) + 1
        else:
            session.flash = "Unknown product"
        return redirect(sid, "/cart")

    @app.post("/cart/update")
    async def cart_update(request: Request) -> Response:
        sid, session = session_for(request)
        form = await _form(request)
        product = form.get("product", "")
        try:
            quantity = int(form.get("quantity", ""))
        except ValueError:
            quantity = 0
        if product not in session.cart:
            session.flash = "That item is not in your cart"
        elif 1 <= quantity <= 99 or on("cart.negative_quantity_accepted"):
            session.cart[product] = quantity
        else:
            session.flash = "Quantity must be between 1 and 99"
        return redirect(sid, "/cart")

    @app.post("/cart/remove")
    async def cart_remove(request: Request) -> Response:
        sid, session = session_for(request)
        product = (await _form(request)).get("product", "")
        if product in session.cart:
            if on("cart.remove_wrong_item") and len(session.cart) > 1:
                product = next(p for p in session.cart if p != product)
            del session.cart[product]
        return redirect(sid, "/cart")

    @app.post("/cart/discount")
    async def cart_discount(request: Request) -> Response:
        sid, session = session_for(request)
        code = (await _form(request)).get("code", "").strip().upper()
        if code != DISCOUNT_CODE:
            session.flash = "Unknown discount code"
        elif session.discount:
            session.flash = "Code already applied"
        else:
            session.discount = True
        return redirect(sid, "/cart")

    @app.get("/cart")
    def cart(request: Request) -> Response:
        sid, session = session_for(request)
        if not session.cart:
            return page(sid, session, "Cart", "<p>Your cart is empty</p>")
        lines = [(_BY_ID[pid], quantity) for pid, quantity in session.cart.items()]
        subtotal = sum(p.cents * q for p, q in lines)
        if on("cart.total_ignores_quantity"):
            subtotal = sum(p.cents for p, _ in lines)
        discount = 0
        if session.discount:
            rate = 0.81 if on("cart.discount_applied_twice") else 0.9
            discount = subtotal - round(subtotal * rate)
        summary = (
            f'<p role="status">Subtotal: {money(subtotal)}</p>'
            + (f'<p role="status">Discount: {money(-discount)}</p>' if discount else "")
            + f'<p role="status">Total: {money(subtotal - discount)}</p>'
        )
        rows = "".join(
            f"<tr><td>{escape(p.name)}</td><td>{money(p.cents)}</td><td>"
            '<form method="post" action="/cart/update">'
            f'<input type="hidden" name="product" value="{p.id}">'
            f'<label>Quantity for {escape(p.name)} <input name="quantity" value="{q}"></label>'
            f'<button type="submit">Update {escape(p.name)}</button></form></td><td>'
            '<form method="post" action="/cart/remove">'
            f'<input type="hidden" name="product" value="{p.id}">'
            f'<button type="submit">Remove {escape(p.name)}</button></form></td></tr>'
            for p, q in lines
        )
        body = (
            f"{summary}<table><tr><th>Item</th><th>Price</th><th>Quantity</th><th></th></tr>"
            f"{rows}</table>"
            '<form method="post" action="/cart/discount"><label>Discount code '
            '<input name="code"></label><button type="submit">Apply code</button></form>'
            '<form method="post" action="/checkout">'
            '<button type="submit" data-qa-destructive>Place order</button></form>'
        )
        return page(sid, session, "Cart", body)

    @app.post("/checkout")
    def checkout() -> PlainTextResponse:
        return PlainTextResponse("Checkout is disabled in the benchmark. Nothing was purchased.")

    admin = FastAPI(title="QA shop admin", docs_url=None, redoc_url=None, openapi_url=None)

    @admin.post("/reset")
    def reset() -> JSONResponse:
        return JSONResponse(state.reset())

    @admin.get("/health")
    def health() -> dict[str, object]:
        return {"status": "ok", "defects": len(defects)}

    return Benchmark(app=app, admin=admin, state=state, defects=defects)


_LOGIN_FORM = (
    '<form method="post" action="/login">'
    '<label>Username <input name="username" autocomplete="off"></label>'
    '<label>Password <input name="password" type="password"></label>'
    '<button type="submit">Log in</button></form>'
)


def defects_from_env(value: str | None = None) -> frozenset[str]:
    raw = os.environ.get("BENCHMARK_DEFECTS", "") if value is None else value
    return frozenset(item.strip() for item in raw.split(",") if item.strip())
