"""Print changed numeric cells from two JSON files, including added or lost cells."""

import argparse
import csv
import json
import sys
from decimal import Decimal
from pathlib import Path


def numbers(value, path="$"):
    if isinstance(value, dict):
        for key, item in value.items():
            yield from numbers(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from numbers(item, f"{path}[{index}]")
    elif isinstance(value, Decimal):
        yield path, value


def read_cells(path):
    return dict(
        numbers(
            json.loads(
                path.read_text(), parse_float=Decimal, parse_int=Decimal
            )
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    args = parser.parse_args()
    old, new = read_cells(args.old), read_cells(args.new)
    writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    writer.writerow(("path", "old", "new", "difference"))
    for path in sorted(old.keys() | new.keys()):
        a, b = old.get(path), new.get(path)
        if a != b:
            delta = b - a if a is not None and b is not None else None
            writer.writerow((path, a, b, delta))


if __name__ == "__main__":
    main()
