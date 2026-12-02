"""Install the local Django Oscar shop into var/oscar (git-ignored) and seed its catalogue.

    uv run python -m scripts.setup_oscar

Downloads django-oscar and its dependencies, at the versions pinned in
benchmark/oscar_site/requirements.txt, from PyPI into the shop's own virtual environment.
Nothing is added to the project environment. Then it creates the shop's SQLite database and
seeds three products and the SAVE10 voucher (benchmark/oscar_site/seed.py). Safe to rerun.
The shop only ever serves on 127.0.0.1 (`./start.sh --site oscar`).
"""

import shutil
import subprocess
import sys
from pathlib import Path

from benchmark.oscar import serve

REQUIREMENTS = serve.ROOT / "benchmark" / "oscar_site" / "requirements.txt"


def commands(state: Path = serve.STATE) -> list[list[str]]:
    uv = shutil.which("uv") or "uv"
    python = str(serve.python(state))
    settings = ["--settings", "benchmark.oscar_site.settings"]
    return [
        [uv, "venv", "--allow-existing", "--python", "3.12", str(state / ".venv")],
        [uv, "pip", "install", "--python", python, "-r", str(REQUIREMENTS)],
        [python, "-m", "django", "migrate", "--no-input", *settings],
        [python, "-m", "benchmark.oscar_site.seed"],
    ]


def main(state: Path = serve.STATE) -> int:
    state.mkdir(parents=True, exist_ok=True)
    env = serve.environment(state)
    for command in commands(state):
        print("+", " ".join(command), flush=True)
        if subprocess.run(command, cwd=serve.ROOT, env=env, check=False).returncode != 0:
            print("Oscar setup failed at the step above.", file=sys.stderr)
            return 1
    print(f"Oscar shop ready in {state}. Start it with: ./start.sh --site oscar")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
