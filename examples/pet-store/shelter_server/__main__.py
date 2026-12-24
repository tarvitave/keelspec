"""`python -m shelter_server catalog|adoptions` runs that tool's server on stdio."""
import sys

from .server import SERVERS

if len(sys.argv) != 2 or sys.argv[1] not in SERVERS:
    sys.exit(f"usage: python -m shelter_server {{{'|'.join(SERVERS)}}}")
SERVERS[sys.argv[1]].run()
