import json
import unittest
from wj_pubmed_search import search_pubmed

class PubmedTests(unittest.TestCase):
    def test_metadata_and_scope(self):
        calls = []
        def transport(path):
            calls.append(path)
            data = {"esearchresult":{"idlist":["123"]}} if len(calls)==1 else {"result":{"123":{"uid":"123","title":"Fixture","articleids":[{"idtype":"doi","value":"10.1234/ABC"}]}}}
            return json.dumps(data).encode()
        result = search_pubmed({"public_query":"clock paper","confirmed":True}, transport=transport)
        self.assertEqual(result["items"][0]["doi"], "10.1234/abc")
        self.assertEqual(len(calls), 2)
        self.assertFalse(result["full_text_verified"])
        self.assertIn("term=clock+paper", calls[0])
    def test_private_field_rejected(self):
        with self.assertRaises(PermissionError):
            search_pubmed({"public_query":"test","confirmed":True,"selection":"private"}, transport=lambda p:self.fail())
    def test_invalid_ids(self):
        with self.assertRaises(ValueError):
            search_pubmed({"public_query":"test","confirmed":True}, transport=lambda p:b'{"esearchresult":{"idlist":["bad"]}}')
    def test_empty(self):
        result = search_pubmed({"public_query":"test","confirmed":True}, transport=lambda p:b'{"esearchresult":{"idlist":[]}}')
        self.assertEqual(result["items"], [])

if __name__ == "__main__":
    unittest.main()
