"""Trusted deterministic subprocess fixture. Runs only inside the offline test sandbox."""

import json
import os
import signal
import socket
import sys


def main() -> None:
    raw_identity, mode, port, path = sys.argv[1:]
    identity = json.loads(raw_identity)

    def emit(event: str, seq: int, **payload: object) -> None:
        print(json.dumps({"event": event, "seq": seq, "identity": identity, **payload}), flush=True)

    if mode == "canaries":
        if (
            "OPENAI_API_KEY" in os.environ
            or "PROTOTYPE_SECRET_CANARY" in os.environ
            or os.path.exists(path)
        ):
            return
        try:
            with socket.create_connection(("127.0.0.1", int(port)), timeout=0.2):
                return
        except OSError:
            pass
        emit("start", 1)
        emit("network", 2)
        return
    if mode == "reordered":
        emit("activate", 1, control="find_ceramic_mug")
        return
    emit("start", 1)
    if mode in {"shell", "file", "network", "mcp"}:
        emit(mode, 2)
        return
    if mode == "malformed":
        print("{", flush=True)
        return
    if mode == "oversize":
        print("x" * 2048, flush=True)
        return
    if mode == "duplicate":
        emit("start", 1)
        return
    if mode == "forge_evidence":
        emit("activate", 2, control="find_ceramic_mug", evidence_ref="forged.png")
        return
    if mode == "unknown_control":
        emit("activate", 2, control="other")
        return
    if mode in {"wrong_attempt", "wrong_worker", "wrong_run", "wrong_session"}:
        field = mode.removeprefix("wrong_")
        identity[field] = {
            "attempt": 2,
            "worker": "another-worker",
            "run": "f" * 32,
            "session": "c" * 32,
        }[field]
        emit("activate", 2, control="find_ceramic_mug")
        return
    if mode == "fork_and_wait":
        reader, writer = os.pipe()
        if os.fork() == 0:
            os.close(reader)
            os.setsid()
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            os.write(writer, b"x")
            os.close(writer)
            while True:
                signal.pause()
        os.close(writer)
        if os.read(reader, 1) != b"x":
            return
        os.close(reader)
        emit("activate", 2, control="find_ceramic_mug")
        while True:
            signal.pause()
    if mode not in {
        "normal",
        "missing_usage",
        "bad_usage",
        "bad_usage_schema",
        "late_duplicate",
        "trailing",
    }:
        return
    for seq, control in enumerate(
        ("find_ceramic_mug", "add_ceramic_mug", "set_mug_quantity_two"), start=2
    ):
        emit("activate", seq, control=control)
    emit("claim", 5, evidence_action=3)
    if mode == "missing_usage":
        return
    if mode == "bad_usage_schema":
        emit("usage", 6, input_tokens="8", output_tokens=4)
        return
    emit(
        "usage",
        5 if mode == "late_duplicate" else 6,
        input_tokens=7 if mode == "bad_usage" else 8,
        output_tokens=4,
    )
    if mode == "trailing":
        emit("start", 1)


if __name__ == "__main__":
    main()
