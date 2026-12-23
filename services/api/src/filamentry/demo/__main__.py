"""``python -m filamentry.demo``: loads the sample library and spools into an empty library."""

import sys

from filamentry.core.database import unit_of_work
from filamentry.core.errors import ConflictError
from filamentry.demo.seed import Loaded, load_demo

_ANSWERS = {
    Loaded.LOADED: "The demo data is loaded.",
    Loaded.ALREADY_THERE: "The demo data was loaded already. Nothing changed.",
}


def main() -> int:
    try:
        with unit_of_work() as session:
            loaded = load_demo(session)
    except ConflictError as refusal:
        sys.stderr.write(f"{refusal.detail}\n")

        return 1

    sys.stdout.write(f"{_ANSWERS[loaded]}\n")

    return 0


if __name__ == "__main__":
    sys.exit(main())
