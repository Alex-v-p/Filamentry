"""``python -m filamentry.demo``: loads the demo data beside what is there, as Settings does."""

import sys

from filamentry.core.errors import ConflictError
from filamentry.demo.loading import load
from filamentry.demo.seed import Loaded

_ANSWERS = {
    Loaded.LOADED: "The demo data is loaded.",
    Loaded.ALREADY_THERE: "The demo data was loaded already. Nothing changed.",
}


def main() -> int:
    try:
        loaded = load()
    except ConflictError as refusal:
        sys.stderr.write(f"{refusal.detail}\n")

        return 1

    sys.stdout.write(f"{_ANSWERS[loaded]}\n")

    return 0


if __name__ == "__main__":
    sys.exit(main())
