"""The shelter's JSON API over HTTP, on the standard library's http.server.

    GET  /pets              the pets that can be adopted
    GET  /pets/<pet_id>     one pet
    POST /adoptions         {"pet_id", "adopter_name", "adopter_email"}
"""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import catalog
from .adoptions import AdoptionError, Adoptions


def make_server(host: str = "127.0.0.1", port: int = 8000,
                pets: list[dict] | None = None) -> ThreadingHTTPServer:
    pets = catalog.load() if pets is None else pets
    adoptions = Adoptions(pets)

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: int, body: object) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0].rstrip("/")
            if path == "/pets":
                return self._send(200, catalog.list_pets(pets))
            if path.startswith("/pets/"):
                pet = catalog.get_pet(pets, path.removeprefix("/pets/"))
                return self._send(200, pet) if pet else self._send(404, {"error": "no such pet"})
            self._send(404, {"error": "not found"})

        def do_POST(self) -> None:
            if self.path.rstrip("/") != "/adoptions":
                return self._send(404, {"error": "not found"})
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                record = adoptions.adopt(body["pet_id"], body["adopter_name"],
                                         body["adopter_email"])
            except (ValueError, KeyError, TypeError) as exc:
                message = str(exc) if isinstance(exc, AdoptionError) else "bad request"
                return self._send(400, {"error": message})
            self._send(201, record)

        def log_message(self, *args: object) -> None:
            pass

    return ThreadingHTTPServer((host, port), Handler)
