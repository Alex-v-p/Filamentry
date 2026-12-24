"""The entry about a value that changed on two devices, of which the owner kept one.

D9, "changed on another device": it stands beside the entry of the save itself, in the same step.
Nothing else says that the other value ever existed.
"""

from collections.abc import Sequence
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor, LinkedItem, NamePart
from filamentry.activity.sentences import change, shortened
from filamentry.core.text import VisibleName

# A form has a handful of fields.
MAX_KEPT_VALUES = 50

_ShownText = Annotated[VisibleName, Field(max_length=4000)]


class KeptValue(BaseModel):
    """One field of the question "This changed on another device", as the page showed it.

    ``was_typed_here``: the value that wasn't used was the owner's own, typed on this device.
    """

    field: Annotated[VisibleName, Field(max_length=100)]
    kept: _ShownText
    not_used: _ShownText
    was_typed_here: bool = False


# For the request of every record that two devices can change.
NotUsed = Annotated[list[KeptValue], Field(max_length=MAX_KEPT_VALUES)]


def record_kept_values(
    session: Session, actor: Actor, action: str, item: LinkedItem, values: Sequence[KeptValue]
) -> UUID | None:
    """Writes the entry, in the transaction of the save. Without values there is none.

    ``action`` is ``<kind>.values_kept`` and ``item`` the record that was changed.
    """
    if not values:
        return None

    name = item if item.name else "it"

    if len(values) == 1:
        [only] = values
        sentence = t"Kept {NamePart(shortened(only.kept))} for {only.field} of {name}"
    else:
        sentence = t"Kept {len(values)} values of {name}"

    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=action,
            target_type=item.kind,
            target_id=item.id,
            target_label=item.name,
            sentence=sentence,
            detail=" ".join(_not_used(one, is_only=len(values) == 1) for one in values),
            items=(item,),
            changes={one.field: change(one.not_used, one.kept) for one in values},
        ),
    )


def _not_used(value: KeptValue, *, is_only: bool) -> str:
    source = "typed on this device" if value.was_typed_here else "from the other device"
    text = f"Not used, {source}: {shortened(value.not_used)}."

    return text if is_only else f"{value.field}: {text[:1].lower()}{text[1:]}"
