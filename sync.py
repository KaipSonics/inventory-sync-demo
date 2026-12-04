"""Portable inventory-sync demo. All writes go to an in-process fake."""
import argparse
import csv
import json
import time
from pathlib import Path


class FakeMarketplace:
    def __init__(self, initial):
        self.stocks = dict(initial)
        self.writes = 0

    def put(self, batch):
        self.writes += 1
        self.stocks.update(batch)

    def verify(self, batch):
        return [sku for sku, amount in batch.items() if self.stocks.get(sku) != amount]


def sync(path, marketplace, *, now=None, max_age=3600, batch_size=2):
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    report = dict(state="ok", planned=0, confirmed=0, unknown=[],
                  invalid_rows=[], conflicting={}, failures=[])
    try:
        if (time.time() if now is None else now) - path.stat().st_mtime > max_age:
            raise TimeoutError("CSV устарел")
        with path.open(newline="", encoding="utf-8-sig") as src:
            rows = csv.DictReader(src, strict=True)
            if rows.fieldnames != ["sku", "quantity"]:
                raise ValueError("ожидается заголовок sku,quantity")
            candidates = {}
            for row in rows:
                sku = row["sku"]
                try:
                    if not sku or None in row:
                        raise ValueError
                    value = int(row["quantity"])
                    if value < 0:
                        raise ValueError
                except (TypeError, ValueError):
                    report["invalid_rows"].append(rows.line_num)
                    continue
                candidates.setdefault(sku, set()).add(value)
    except (OSError, ValueError, csv.Error, UnicodeError) as exc:
        report.update(state="operator_required", reason=str(exc))
        return report
    known = set(marketplace.stocks)
    pending = {}
    for sku, values in candidates.items():
        if len(values) > 1:
            report["conflicting"][sku] = sorted(values)
        elif sku not in known:
            report["unknown"].append(sku)
        else:
            pending[sku] = next(iter(values))
    report["planned"] = len(pending)
    items = list(pending.items())
    for i in range(0, len(items), batch_size):
        batch = dict(items[i:i + batch_size])
        for attempt in range(2):
            try:
                marketplace.put(batch)
                mismatches = marketplace.verify(batch)
                report["confirmed"] += len(batch) - len(mismatches)
                report["failures"].extend(mismatches)
                break
            except OSError:
                if attempt:
                    report["failures"].extend(batch)
    if report["failures"]:
        report["state"] = "partial_failure"
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, help="Свой CSV с заголовком sku,quantity")
    args = parser.parse_args()
    fake = FakeMarketplace({"DEMO-01": 8, "DEMO-02": 9, "DEMO-03": 4,
                            "DEMO-04": 6, "DEMO-NOT-IN-CSV": 11})
    if args.csv is None:
        # A fresh copy of the bundled fixture, including after a long-lived clone.
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as directory:
            sample = Path(directory) / "stocks.csv"
            sample.write_bytes(Path(__file__).with_name("sample.csv").read_bytes())
            result = sync(sample, fake)
    else:
        result = sync(args.csv, fake)
    print(json.dumps({**result, "batches_written": fake.writes,
                      "fake_marketplace": fake.stocks}, ensure_ascii=False, indent=2))
    return {"ok": 0, "operator_required": 2, "partial_failure": 3}[result["state"]]


if __name__ == "__main__":
    raise SystemExit(main())
