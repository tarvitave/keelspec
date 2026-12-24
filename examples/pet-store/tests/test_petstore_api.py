import json
import threading
import unittest
import urllib.error
import urllib.request

from petstore import catalog
from petstore.api import make_server


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.server = make_server(port=0, pets=catalog.load())
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def get(self, path):
        with urllib.request.urlopen(self.base + path) as r:
            return r.status, json.load(r)

    def post(self, path, body):
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    def test_lists_pets(self):
        status, pets = self.get("/pets")
        self.assertEqual(status, 200)
        self.assertEqual(len(pets), 5)

    def test_adopts_a_pet_once(self):
        body = {"pet_id": "P-103", "adopter_name": "Sam Lee", "adopter_email": "sam@example.com"}
        self.assertEqual(self.post("/adoptions", body)[0], 201)
        status, err = self.post("/adoptions", body)
        self.assertEqual(status, 400)
        self.assertIn("already been adopted", err["error"])


if __name__ == "__main__":
    unittest.main()
