import unittest

from petstore import catalog
from petstore.adoptions import AdoptionError, Adoptions


class AdoptionsTest(unittest.TestCase):
    def setUp(self):
        self.adoptions = Adoptions(catalog.load())

    def test_adopting_charges_the_fee_and_marks_the_pet(self):
        record = self.adoptions.adopt("P-101", "Sam Lee", "sam@example.com")
        self.assertEqual(record["fee_minor"], 15000)
        self.assertEqual(catalog.get_pet(self.adoptions.pets, "P-101")["status"], "adopted")

    def test_a_pet_has_one_home(self):
        self.adoptions.adopt("P-102", "Sam Lee", "sam@example.com")
        with self.assertRaises(AdoptionError):
            self.adoptions.adopt("P-102", "Ana Ruiz", "ana@example.com")

    def test_an_adopted_pet_cannot_be_adopted_again(self):
        with self.assertRaises(AdoptionError):
            self.adoptions.adopt("P-106", "Sam Lee", "sam@example.com")

    def test_an_adopter_needs_a_name_and_email(self):
        with self.assertRaises(AdoptionError):
            self.adoptions.adopt("P-103", " ", "not-an-email")


if __name__ == "__main__":
    unittest.main()
