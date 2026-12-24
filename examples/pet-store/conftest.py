"""Lets the repository's own pytest run import `petstore` and `servers` from here.

In your own copy you don't need it: `python -m unittest discover -s tests -q`, run
from this folder, already finds them.
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
