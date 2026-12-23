"""Forgotten password: ``python -m filamentry.auth.reset`` inside the API container."""

import sys

from filamentry.auth import service
from filamentry.core.correlation import correlation
from filamentry.core.database import unit_of_work


def main() -> None:
    with correlation(), unit_of_work() as session:
        code = service.reset_password(session)

    sys.stdout.write("The password is cleared and every device is signed out.\n")

    if code is None:
        sys.stdout.write(
            "Set a new password with the setup code from your installation settings "
            "(FILAMENTRY_AUTH_SETUP_TOKEN).\n"
        )
    else:
        sys.stdout.write(f"Set a new password with this one-time setup code: {code}\n")


if __name__ == "__main__":
    main()
