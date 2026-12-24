"""The pet catalogue (FEAT-browse-pets): which animals the shelter has."""
from __future__ import annotations

import json
import pathlib

DATA = pathlib.Path(__file__).resolve().parent.parent / "data" / "pets.json"


def load(path: pathlib.Path = DATA) -> list[dict]:
    """Every pet in the data file, adopted or not."""
    return json.loads(path.read_text(encoding="utf-8"))


def list_pets(pets: list[dict]) -> list[dict]:
    """The pets that can still be adopted, in catalogue order."""
    return [p for p in pets if p["status"] == "available"]


def get_pet(pets: list[dict], pet_id: str) -> dict | None:
    """One pet by id, or None."""
    return next((p for p in pets if p["pet_id"] == pet_id), None)
