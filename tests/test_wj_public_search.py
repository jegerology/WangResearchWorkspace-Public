import unittest
from wj_public_search import search

def provider(*rows):
    return lambda req: {"state":"metadata","items":list(rows),"response_sha256":"fixture"}

def fail(req):
    raise OSError("private transport diagnostic")

class PublicSearchTests(unittest.TestCase):
    def request(self, p="both"):
        return {"provider":p,"public_query":"clock paper","confirmed":True}
    def test_exact_doi_combines_not_titles(self):
        a=provider({"title":"same","doi":"10.1234/A"})
        b=provider({"title":"different","doi":"10.1234/a","pmid":"1"},{"title":"same","doi":None})
        x=search(self.request(),crossref=a,pubmed=b)
        self.assertEqual(len(x["items"]),2)
        self.assertEqual(len(x["items"][0]["records"]),2)
        self.assertFalse(x["full_text_verified"])
    def test_partial_and_failure(self):
        x=search(self.request(),crossref=fail,pubmed=provider())
        self.assertEqual(x["providers"],{"crossref":"unavailable","pubmed":"ok"})
        self.assertEqual(x["state"],"metadata")
        self.assertEqual(search(self.request(),crossref=fail,pubmed=fail)["state"],"unavailable")
    def test_selection_and_private_field(self):
        x=search(self.request("pubmed"),crossref=lambda r:self.fail(),pubmed=provider())
        self.assertEqual(x["providers"],{"pubmed":"ok"})
        with self.assertRaises(PermissionError):
            search(dict(self.request(),selection="private"),crossref=lambda r:self.fail())

if __name__=="__main__":
    unittest.main()
