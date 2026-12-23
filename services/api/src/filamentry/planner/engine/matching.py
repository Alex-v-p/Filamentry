"""Which spools a channel may use. Similar is never good enough: only what the owner accepted."""

from filamentry.planner.engine.types import ChannelNeed, FilamentMatch, Spool, SpoolPin


def same_text(left: str | None, right: str | None) -> bool:
    if left is None or right is None:
        return False

    return left.strip().casefold() == right.strip().casefold()


def matches(spool: Spool, wanted: FilamentMatch) -> bool:
    if wanted.spool_id is not None and wanted.spool_id != spool.id:
        return False

    fields = (
        (wanted.material, spool.material),
        (wanted.colour, spool.colour),
        (wanted.brand, spool.brand),
        (wanted.finish, spool.finish),
        (wanted.family, spool.family),
    )

    return all(want is None or same_text(want, have) for want, have in fields)


def is_accepted(spool: Spool, need: ChannelNeed, pin: SpoolPin | None = None) -> bool:
    """The saved filament or an accepted alternative.

    A pin narrows the choice. It only widens it when the plate's own filament is unknown: then the
    owner naming a spool is the answer, not an override.
    """
    if pin is not None and pin.spool_id != spool.id:
        return False

    if need.only is not None and not matches(spool, need.only):
        return False

    if need.material is None or need.colour is None:
        if pin is not None:
            return True
    elif matches(spool, FilamentMatch(material=need.material, colour=need.colour)):
        return True

    return any(matches(spool, alternative) for alternative in need.alternatives)
