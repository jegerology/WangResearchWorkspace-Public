import unittest
from datetime import date
from wj_metric_evidence import select

class MetricTests(unittest.TestCase):
    def setUp(self):
        self.old=("1234-5679","jcr-if","journal",2024,"fixture-2025","fixture-authority","a"*64,date(2025,7,1),"4.0")
        self.new=("1234-5679","jcr-if","journal",2025,"fixture-2026","fixture-authority","b"*64,date(2026,7,1),"5.0")
    def get(self,rows,**kw):
        return select(rows,**(dict(journal_issns=["1234-5679"],system="jcr-if",category="journal",approved_evidence=set(rows),today=date(2026,12,11))|kw))
    def test_latest_and_publication_year(self):
        self.assertEqual(self.get([self.old,self.new])["year"],2025)
        self.assertEqual(self.get([self.old,self.new],year=2024)["year"],2024)
    def test_unverified_and_future(self):
        self.assertIsNone(self.get([self.new],approved_evidence=set())["value"])
        self.assertIsNone(self.get([self.new],today=date(2025,12,1))["value"])
    def test_conflict(self):
        other=self.new[:-1]+("6.0",)
        self.assertEqual(self.get([self.new,other])["state"],"conflict")
    def test_different_system_not_substitute(self):
        self.assertEqual(self.get([self.new],system="cas-zone")["state"],"unverified")
    def test_no_missing_year_invention(self):
        self.assertIsNone(self.get([self.old,self.new],year=2026)["value"])
