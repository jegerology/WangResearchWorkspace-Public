import unittest
from wj_model_lease import ModelLease, ResourceBusy

class LeaseTests(unittest.TestCase):
    def setUp(self):
        self.lease = ModelLease()
        self.admission = {"name":"fixture","ram_mib":1000,"vram_mib":2000,"inferred":False}
        self.kw = {"ram_mib":2000,"vram_mib":3000,"gpu_allowed":True}
    def test_exclusive_and_release(self):
        with self.lease.acquire(self.admission, **self.kw):
            with self.assertRaises(ResourceBusy):
                with self.lease.acquire(self.admission, **self.kw):
                    self.fail()
        with self.lease.acquire(self.admission, **self.kw):
            pass
    def test_release_on_error(self):
        with self.assertRaises(RuntimeError):
            with self.lease.acquire(self.admission, **self.kw):
                raise RuntimeError("fixture")
        with self.lease.acquire(self.admission, **self.kw):
            pass
    def test_budget(self):
        with self.assertRaises(ResourceBusy):
            with self.lease.acquire(self.admission, ram_mib=500, vram_mib=3000, gpu_allowed=True):
                self.fail()

if __name__ == "__main__":
    unittest.main()
