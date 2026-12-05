"""Runs inside one attempt's bubblewrap sandbox. Standard library only.

`run`    starts the attempt-local ingress, then the Codex CLI. The ingress accepts plain HTTP on
         127.0.0.1:17771 (the only address the sandbox's network namespace has) and relays each
         connection, byte for byte, to the broker socket. It holds no credential.
`bridge` is the MCP server command Codex starts. It relays stdio to the gateway socket.

The supervisor mounts /run/qa read-only with: broker.sock, gateway.sock, config.toml,
catalog.json, prompt.txt and token. /codex/codex is the pinned CLI binary.
"""

import os
import shutil
import socket
import subprocess
import sys
import threading

RUN = "/run/qa"
INGRESS = ("127.0.0.1", 17771)
CHUNK = 65536


def _pump(source: socket.socket, sink: socket.socket) -> None:
    try:
        while data := source.recv(CHUNK):
            sink.sendall(data)
    except OSError:
        pass
    finally:
        for end, how in ((sink, socket.SHUT_WR), (source, socket.SHUT_RD)):
            try:
                end.shutdown(how)
            except OSError:
                pass


def _relay(client: socket.socket) -> None:
    upstream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        upstream.connect(f"{RUN}/broker.sock")
    except OSError:
        client.close()
        upstream.close()
        return
    back = threading.Thread(target=_pump, args=(upstream, client), daemon=True)
    back.start()
    _pump(client, upstream)
    back.join()
    client.close()
    upstream.close()


def _ingress(listener: socket.socket) -> None:
    while True:
        client, _ = listener.accept()
        threading.Thread(target=_relay, args=(client,), daemon=True).start()


def run() -> int:
    home = "/tmp/codex-home"
    work = "/tmp/work"
    os.makedirs(home, mode=0o700)
    os.makedirs(work, mode=0o700)
    shutil.copyfile(f"{RUN}/config.toml", f"{home}/config.toml")
    shutil.copyfile(f"{RUN}/catalog.json", f"{home}/catalog.json")
    with open(f"{RUN}/token", encoding="ascii") as item:
        token = item.read().strip()
    with open(f"{RUN}/prompt.txt", "rb") as item:
        prompt = item.read()

    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(INGRESS)
    listener.listen(4)
    threading.Thread(target=_ingress, args=(listener,), daemon=True).start()

    env = {
        "PATH": "/usr/bin:/bin",
        "LANG": "C",
        "HOME": "/tmp",
        "CODEX_HOME": home,
        "QA_ATTEMPT_BEARER": token,
    }
    command = [
        "/codex/codex",
        "--ask-for-approval",
        "never",
        "exec",
        "--sandbox",
        "read-only",
        "--strict-config",
        "--json",
        "--ephemeral",
        "--skip-git-repo-check",
        "-C",
        work,
        "-",
    ]
    process = subprocess.run(command, input=prompt, env=env, stderr=subprocess.DEVNULL, check=False)
    return process.returncode


def bridge() -> int:
    gateway = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    gateway.connect(f"{RUN}/gateway.sock")

    def down() -> None:
        try:
            while data := gateway.recv(CHUNK):
                os.write(1, data)
        except OSError:
            pass
        os._exit(0)

    threading.Thread(target=down, daemon=True).start()
    try:
        while data := os.read(0, CHUNK):
            gateway.sendall(data)
    except OSError:
        pass
    try:
        gateway.shutdown(socket.SHUT_WR)
    except OSError:
        pass
    threading.Event().wait(5)
    return 0


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) == 2 else ""
    if mode == "run":
        sys.exit(run())
    if mode == "bridge":
        sys.exit(bridge())
    sys.exit(2)
