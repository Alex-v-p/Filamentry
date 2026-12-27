"""Which pictures the app keeps, and where. Saving and deleting them comes with camera detection.

All folders are below ``FILAMENTRY_PICTURES_DIR``. The recent camera pictures stay in the cache:
"Clear cache" may take those, never these. ``frames`` still keeps what the present detector and
trials use, below ``ai/``.
"""

from enum import StrEnum

from filamentry.alerts.contracts import PICTURES_FOLDER as ALERTS_FOLDER

TRIALS_FOLDER = "trials"
SAVED_FOLDER = "saved"  # "Save pictures of my next print"

# What storage counts, backs up and never clears.
KEPT_FOLDERS = (ALERTS_FOLDER, TRIALS_FOLDER, SAVED_FOLDER)


class PictureOrigin(StrEnum):
    """Where a picture came from, stored with it for good. It decides which trial may have it.

    The first two have the values of ``AlertPictureOrigin``.
    """

    OWN_PRINTER = "own_printer"
    RECORDING = "recording"
    SAMPLE_SET = "sample_set"
    OWNER_FILE = "owner_file"  # chosen by the owner; also the origin when it isn't known
