import argparse
import json
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "seed_data" / "dhikr_seed.json"
LANGS = ("en", "guj", "hin", "ur", "ar", "sw")
FIELDS = ("position",) + tuple(
    f"{lang}_{suffix}"
    for lang in LANGS
    for suffix in ("short_name", "full_name", "fazilat")
)


def load(path=SOURCE):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    rows = data["dhikrs"]
    if (
        data["module"] != "dhikr"
        or data["collection"] != "durood"
        or data["schema_version"] != 1
    ):
        raise ValueError("Unexpected dataset")
    if (
        len(rows) != 45
        or sorted(r["position"] for r in rows) != list(range(1, 46))
        or len({r["seed_key"] for r in rows}) != 45
    ):
        raise ValueError("Invalid count, positions or seed keys")
    for r in rows:
        for field in FIELDS[1:]:
            v = r[field]
            if v is not None and not isinstance(v, str):
                raise ValueError(f"Invalid {field}")
            if field.endswith("short_name") and (
                not v or not v.strip() or len(v) > 255
            ):
                raise ValueError(f"Invalid title: {field}")
        if r["seed_key"] + ".xml" != r["source"]["detail_layout"]:
            raise ValueError("Source mapping mismatch")
    if len({r["en_short_name"].strip().casefold() for r in rows}) != 45:
        raise ValueError("Duplicate titles")
    return rows


def main() -> None:
    """Deprecated entry point: use `python seed.py --only dhikrs`."""
    p = argparse.ArgumentParser(description="Validate the dhikr dataset (seeding: python seed.py --only dhikrs)")
    p.add_argument("--source", type=Path, default=SOURCE)
    rows = load(p.parse_args().source)
    print(json.dumps({"records": len(rows)}, indent=2))


if __name__ == "__main__":
    main()
