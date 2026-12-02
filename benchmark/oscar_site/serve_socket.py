"""Serve the Oscar shop on a listening socket the launcher already bound to 127.0.0.1.

Runs in the shop's own interpreter (var/oscar/.venv):

    python -m benchmark.oscar_site.serve_socket <fd>

The launcher reserves every port before it starts a service, so no other process can take
the shop's port in between. Django's runserver cannot adopt a socket, so this uses the
standard library's WSGI server, one thread per request, with Django's static-file handler
for Oscar's CSS and scripts (DEBUG stays off).
"""

import os
import socket
import sys
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer


class _Server(ThreadingMixIn, WSGIServer):
    daemon_threads = True


class _Quiet(WSGIRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        sys.stderr.write(f"{self.command} {self.path} {args[1] if len(args) > 1 else ''}\n")


def main(fd: int) -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "benchmark.oscar_site.settings")
    from django.contrib.staticfiles.handlers import StaticFilesHandler
    from django.core.wsgi import get_wsgi_application

    app = StaticFilesHandler(get_wsgi_application())
    listener = socket.socket(fileno=fd)
    host, port = listener.getsockname()[:2]
    if host != "127.0.0.1":
        raise SystemExit(f"refusing to serve on {host}: loopback only")
    server = _Server((host, port), _Quiet, bind_and_activate=False)
    server.socket.close()
    server.socket = listener
    server.server_name, server.server_port = "127.0.0.1", port
    server.setup_environ()
    server.set_app(app)
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == "__main__":
    main(int(sys.argv[1]))
