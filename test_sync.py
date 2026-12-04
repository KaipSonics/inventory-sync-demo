import os
import tempfile
import unittest
from pathlib import Path

from sync import FakeMarketplace, sync


class InventoryTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.csv = Path(directory.name) / "stocks.csv"
        self.fake = FakeMarketplace({"DEMO-01": 8, "DEMO-02": 9, "DEMO-03": 4,
                                     "DEMO-04": 6, "DEMO-NOT-IN-CSV": 11})

    def test_conflicts_unknown_invalid_zero_and_absent(self):
        self.csv.write_bytes(Path(__file__).with_name("sample.csv").read_bytes())
        result = sync(self.csv, self.fake)
        self.assertEqual(result["confirmed"], 2)
        self.assertEqual(result["unknown"], ["DEMO-UNKNOWN"])
        self.assertEqual(result["invalid_rows"], [6])
        self.assertEqual(result["conflicting"], {"DEMO-03": [4, 5]})
        self.assertEqual(self.fake.stocks, {"DEMO-01": 0, "DEMO-02": 12,
            "DEMO-03": 4, "DEMO-04": 6, "DEMO-NOT-IN-CSV": 11})

    def test_stale_missing_then_fresh(self):
        for exists in (False, True):
            if exists:
                self.csv.write_text("sku,quantity\nDEMO-01,0\n")
                os.utime(self.csv, (100, 100))
            result = sync(self.csv, self.fake, now=3701)
            self.assertEqual(result["state"], "operator_required")
            self.assertEqual(self.fake.writes, 0)
        os.utime(self.csv, (3701, 3701))
        self.assertEqual(sync(self.csv, self.fake, now=3701)["confirmed"], 1)

    def test_bad_header_no_writes(self):
        self.csv.write_text("wrong,heading\nDEMO-01,0\n")
        self.assertEqual(sync(self.csv, self.fake)["state"], "operator_required")
        self.assertEqual(self.fake.writes, 0)

    def test_retry_only_failed_batch_and_stop_after_two_attempts(self):
        self.csv.write_text("sku,quantity\nDEMO-01,0\nDEMO-02,1\n")
        attempts = []
        put = self.fake.put

        def fail_second(batch):
            attempts.extend(batch)
            if "DEMO-02" in batch:
                raise OSError("fake transport failure")
            put(batch)

        self.fake.put = fail_second
        result = sync(self.csv, self.fake, batch_size=1)
        self.assertEqual(attempts, ["DEMO-01", "DEMO-02", "DEMO-02"])
        self.assertEqual(result["state"], "partial_failure")
        self.assertEqual(result["confirmed"], 1)
        self.assertEqual(result["failures"], ["DEMO-02"])

    def test_readback_difference_reported(self):
        self.csv.write_text("sku,quantity\nDEMO-01,0\n")
        self.fake.put = lambda batch: None
        result = sync(self.csv, self.fake)
        self.assertEqual(result["confirmed"], 0)
        self.assertEqual(result["failures"], ["DEMO-01"])


if __name__ == "__main__":
    unittest.main()
