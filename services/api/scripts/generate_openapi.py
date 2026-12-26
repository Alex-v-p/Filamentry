"""Writes the committed API contract: ``python scripts/generate_openapi.py`` (in the container)."""

import json
from pathlib import Path

from filamentry.main import create_app

TARGET = Path(__file__).resolve().parents[1] / "openapi" / "api-v1.json"


def main() -> None:
    schema = create_app().openapi()
    TARGET.parent.mkdir(exist_ok=True)
    TARGET.write_text(json.dumps(schema, indent=2, ensure_ascii=False, sort_keys=True) + "\n")
    print(f"Wrote {TARGET.name}: {len(schema['paths'])} paths")


if __name__ == "__main__":
    main()
