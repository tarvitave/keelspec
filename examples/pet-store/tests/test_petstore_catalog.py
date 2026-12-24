import unittest

from petstore import catalog


class CatalogTest(unittest.TestCase):
    def setUp(self):
        self.pets = catalog.load()

    def test_lists_only_available_pets(self):
        names = [p["name"] for p in catalog.list_pets(self.pets)]
        self.assertIn("Biscuit", names)
        self.assertNotIn("Rex", names)

    def test_gets_one_pet(self):
        self.assertEqual(catalog.get_pet(self.pets, "P-102")["name"], "Mochi")
        self.assertIsNone(catalog.get_pet(self.pets, "P-999"))

    def test_fees_are_whole_minor_units(self):
        for pet in self.pets:
            self.assertIsInstance(pet["fee_minor"], int)


if __name__ == "__main__":
    unittest.main()
