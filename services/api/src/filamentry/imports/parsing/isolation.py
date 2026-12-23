"""Keeping the reader of untrusted files away from the memory and environment of other processes.

The reader runs as the same user as the worker, so file permissions alone would let it read
``/proc/<pid>/environ`` and ``/proc/<pid>/mem``, where the database password and access codes are.
Both steps here need no privileges, image change or container setting.
"""

import ctypes
import os

_PR_SET_DUMPABLE = 4
_PR_SET_NO_NEW_PRIVS = 38

# Landlock system calls, numbered the same on every architecture.
_LANDLOCK_CREATE_RULESET = 444
_LANDLOCK_RESTRICT_SELF = 446

# Asks landlock_create_ruleset for the version of Landlock instead of a ruleset.
_LANDLOCK_CREATE_RULESET_VERSION = 1

# A ruleset has to restrict something; the reader never creates block devices.
_ACCESS_FS_MAKE_BLOCK = 1 << 11


class _Ruleset(ctypes.Structure):
    _fields_ = [("handled_access_fs", ctypes.c_uint64)]


def _libc() -> ctypes.CDLL:
    return ctypes.CDLL(None, use_errno=True)


def landlock_is_available() -> bool:
    version = _libc().syscall(
        ctypes.c_long(_LANDLOCK_CREATE_RULESET),
        None,
        ctypes.c_size_t(0),
        ctypes.c_uint32(_LANDLOCK_CREATE_RULESET_VERSION),
    )

    return bool(version > 0)


def _check(result: int, step: str) -> None:
    """A protection that could not be applied stops the read instead of passing unnoticed."""
    if result != 0:
        raise OSError(ctypes.get_errno(), f"{step} failed")


def hide_this_process() -> None:
    """For the worker: other processes of its user can no longer read its environment or memory.

    A program it starts is readable again, so the reader itself is not affected.
    """
    _check(_libc().prctl(_PR_SET_DUMPABLE, 0, 0, 0, 0), "PR_SET_DUMPABLE")


def restrict_this_process() -> None:
    """For the reader: a Landlock sandbox may not inspect any process outside it.

    This also covers processes that never hid themselves, such as the container's health check.
    Call it before reading the file and before threads start. A kernel without Landlock leaves
    only the worker's own protection above; the worker logs that.
    """
    if not landlock_is_available():
        return

    libc = _libc()
    ruleset = _Ruleset(_ACCESS_FS_MAKE_BLOCK)
    descriptor = libc.syscall(
        ctypes.c_long(_LANDLOCK_CREATE_RULESET),
        ctypes.byref(ruleset),
        ctypes.c_size_t(ctypes.sizeof(ruleset)),
        ctypes.c_uint32(0),
    )

    _check(min(descriptor, 0), "landlock_create_ruleset")

    # Required before an unprivileged process may restrict itself.
    _check(libc.prctl(_PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0), "PR_SET_NO_NEW_PRIVS")
    restricted = libc.syscall(
        ctypes.c_long(_LANDLOCK_RESTRICT_SELF), ctypes.c_int(descriptor), ctypes.c_uint32(0)
    )
    _check(restricted, "landlock_restrict_self")
    os.close(descriptor)
