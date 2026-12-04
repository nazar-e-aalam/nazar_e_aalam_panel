import hashlib
import json
from collections import Counter
from pathlib import Path

from schemas.masnoon_dua import localized

SOURCE = Path(__file__).resolve().parents[1] / "seed_data" / "masnoon_duas_seed.json"


def digest(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()


def load():
    data = json.loads(SOURCE.read_text(encoding="utf-8"))
    cats, entries = data["categories"], data["duas"]
    counts = Counter(e["category_slug"] for e in entries)
    if len(cats) != len({c["slug"] for c in cats}) or len(entries) != len(
        {e["id"] for e in entries}
    ):
        raise ValueError("Duplicate seed identifiers")
    if counts != {c["slug"]: c["entry_count"] for c in cats}:
        raise ValueError("Category counts mismatch")
    for c in cats:
        localized(c["title"])
    for e in entries:
        localized(e["title"])
        if e["entry_number"] < 1:
            raise ValueError("Invalid position")
    return cats, entries


def main() -> None:
    """Deprecated entry point: use `python seed.py --only masnoon-duas`."""
    cats, entries = load()
    print(json.dumps({"categories": len(cats), "duas": len(entries)}, indent=2))


if __name__ == "__main__":
    main()
