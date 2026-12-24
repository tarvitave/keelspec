"""A small pet adoption shelter: the application the KeelSpec course builds on.

Standard library only. `catalog` reads the pets, `adoptions` records who adopts
which pet and for what fee, and `api` serves both as JSON over HTTP:

    python -m petstore            # http://127.0.0.1:8000/pets

Money is integer minor units throughout (CON-fees-in-minor-units): 15000 is $150.00.
"""
