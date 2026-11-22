import os

from fastapi import FastAPI
from fastapi.responses import HTMLResponse


def create_app(broken: bool = False) -> FastAPI:
    app = FastAPI(title="Local login benchmark")

    @app.get("/", response_class=HTMLResponse)
    def login() -> str:
        # Synthetic credentials only. No remote dependencies or actual user accounts.
        success = "false" if broken else "true"
        return """<!doctype html><title>QA Benchmark</title><h1>Demo login</h1>
        <form id="login"><label>Username<input id="username" autocomplete="off"></label>
        <label>Password<input id="password" type="password"></label>
        <button type="submit">Log in</button></form><p id="status" role="status"></p>
        <script>document.querySelector('#login').onsubmit = e => {
          e.preventDefault();
          const valid = document.querySelector('#username').value === 'qa-user'
            && document.querySelector('#password').value === 'demo-password';
          document.querySelector('#status').textContent = valid && SUCCESS
            ? 'Welcome qa-user' : 'Login rejected';
        };</script>""".replace("SUCCESS", success)

    return app


app = create_app(os.getenv("BENCHMARK_BROKEN_LOGIN", "0") == "1")
