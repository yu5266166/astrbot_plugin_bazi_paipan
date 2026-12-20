"""Build the offline index from Unihan (file headers: Unicode 12.0.0)."""
from bisect import bisect_right
import json
import re
import sys
import unicodedata
import zipfile
from pathlib import Path

# First radical number in each stroke class, Kangxi radicals 1 through 214.
STROKE_STARTS = (1, 7, 30, 61, 95, 118, 147, 167, 176, 187, 195, 201, 205, 209, 211, 212, 214)


def records(archive, filename, field):
    member = f"Unihan_{filename}.txt"
    for line in archive.read(member).decode("utf-8").splitlines():
        parts = line.split("\t", 2)
        if len(parts) == 3 and parts[1] == field:
            yield chr(int(parts[0][2:], 16)), parts[2]


def build(source):
    with zipfile.ZipFile(source) as archive:
        variants = {
            char: "".join(chr(int(code, 16)) for code in re.findall(r"U\+([0-9A-F]+)", value))
            for char, value in records(archive, "Variants", "kTraditionalVariant")
        }
        radicals = {}
        for char, value in records(archive, "RadicalStrokeCounts", "kRSKangXi"):
            if not re.fullmatch(r"\d+\.-?\d+", value):
                continue
            number, residual = map(int, value.split("."))
            radical_count = bisect_right(STROKE_STARTS, number)
            if 1 <= number <= 214 and radical_count + residual > 0:
                radical = unicodedata.normalize("NFKC", chr(0x2EFF + number))
                radicals[char] = [radical, radical_count + residual]

    destination = Path(__file__).resolve().parents[1] / "unihan.json"
    destination.write_text(
        json.dumps([radicals, variants], ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    print(f"Wrote {len(radicals)} Kangxi stroke entries and {len(variants)} variants to {destination}")


if __name__ == "__main__":
    build(sys.argv[1])
