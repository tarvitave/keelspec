"""Adoptions (FEAT-adopt-a-pet): who takes a pet home, and the fee they pay.

This file moves money, so product.config.yaml lists it under `delivery.escalate`: a
change here always goes to a person, whatever its risk tier says.
"""
from __future__ import annotations

import itertools

from . import catalog


class AdoptionError(ValueError):
    """An adoption the shelter's rules do not allow."""


class Adoptions:
    """Adoptions for the life of the process. A real shelter would use a database."""

    def __init__(self, pets: list[dict]):
        self.pets = pets
        self.records: dict[str, dict] = {}
        self._ids = itertools.count(1)

    def fee_for(self, pet: dict) -> int:
        """The adoption fee in minor units."""
        return pet["fee_minor"]

    def adopt(self, pet_id: str, adopter_name: str, adopter_email: str) -> dict:
        pet = catalog.get_pet(self.pets, pet_id)
        if pet is None:
            raise AdoptionError(f"no pet {pet_id}")
        if pet["status"] != "available":           # BR-one-home-per-pet
            raise AdoptionError(f"{pet['name']} has already been adopted")
        if not adopter_name.strip() or "@" not in adopter_email:
            raise AdoptionError("an adopter needs a name and an email address")
        fee = self.fee_for(pet)
        if not isinstance(fee, int) or fee < 0:     # CON-fees-in-minor-units
            raise AdoptionError("a fee is a non-negative whole number of minor units")
        pet["status"] = "adopted"
        record = {"adoption_id": f"A-{next(self._ids)}", "pet_id": pet_id,
                  "adopter": {"name": adopter_name, "email": adopter_email},
                  "fee_minor": fee, "currency": pet["currency"]}
        self.records[record["adoption_id"]] = record
        return record
