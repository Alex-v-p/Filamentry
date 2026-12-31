"""Which pictures no clean-up may remove since the last restore.

The data from before a restore is kept until the next good backup and still names older pictures,
while the database in use may not. The mark is set and taken away by ``ai/frames.py``.
"""

from filamentry.core.settings import get_settings

# In the folder for pictures. Its time is the moment of the last restore.
KEPT_MARK = ".kept-since-restore"


def kept_until() -> float:
    """Pictures written up to this time (as of ``st_mtime``) stay. Minus infinity: none do."""
    try:
        return (get_settings().pictures_dir / KEPT_MARK).stat().st_mtime
    except FileNotFoundError:
        return float("-inf")
