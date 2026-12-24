"""`python -m petstore` serves the shelter's API on http://127.0.0.1:8000."""
import contextlib

from .api import make_server

server = make_server()
print("pet store on http://127.0.0.1:8000/pets  (Ctrl+C stops it)")
with contextlib.suppress(KeyboardInterrupt):
    server.serve_forever()
