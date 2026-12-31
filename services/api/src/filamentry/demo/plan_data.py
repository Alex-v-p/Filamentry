"""The accepted plan of the demo: eleven plates of the NAS enclosure (D5, criterion 1)."""

from collections.abc import Mapping
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.demo.data import at, fixed_id
from filamentry.demo.spool_data import SPOOLS, spool_id_of
from filamentry.imports import service as imports
from filamentry.planner import service as planner
from filamentry.planner.contracts import SamplePlan, SamplePlate
from filamentry.spools import service as spools
from filamentry.spools.administration import SpoolFilter

# In the order in which they print: plate, spool, slot, and the spool that comes out of it.
_PLATES = (
    ("01", "B-04", 1, None),
    ("02", "W-02", 2, None),
    ("10", "B-06", 3, None),
    ("04", "W-02", 2, None),
    ("03", "W-02", 2, None),
    ("11", "B-07", 4, None),
    ("05", "B-04", 1, None),
    ("07", "W-02", 2, None),
    ("08", "W-02", 2, None),
    ("06", "B-05", 3, "B-06"),
    ("09", "W-02", 2, None),
)
# Black C, Black D and Black B. The other two are in the printer already.
_SPOOL_LOADS = 3
_ACCEPTED_AT = "2026-01-15 18:10"
# The end of "Two-tone label", which keeps the printer busy until then.
_BED_FREE_AT = "2026-01-15 19:01"


def load_plan(session: Session) -> bool | None:
    """Whether it is accepted. None: a sample spool or the enclosure isn't there, so no plan is."""
    model_id = fixed_id("model:enclosure")
    plates = {
        plate.slicer_plate_id: plate.plate_id
        for plate in imports.plates_for_model(session, model_id)
    }
    spool_ids = _sample_spools(session)

    if any(number not in plates or code not in spool_ids for number, code, *_ in _PLATES):
        return None

    return planner.load_sample_plan(
        session,
        SamplePlan(
            model_id=model_id,
            plates=tuple(
                SamplePlate(
                    plate_id=plates[number],
                    spool_id=spool_ids[code],
                    slot=slot,
                    takes_out_spool_id=None if out is None else spool_ids[out],
                )
                for number, code, slot, out in _PLATES
            ),
            spool_loads=_SPOOL_LOADS,
            accepted_at=at(_ACCEPTED_AT),
            bed_free_at=at(_BED_FREE_AT),
        ),
    )


def _sample_spools(session: Session) -> Mapping[str, UUID]:
    """By the code of the design. The loader gives each its own ID; one from before that is known by
    its code or its name. A used up one is there too: the planner sees that nothing can be reserved
    on it."""
    everything = SpoolFilter(include_retired=True)
    _, total = spools.find_spools(session, everything, limit=0, offset=0)
    found, _ = spools.find_spools(session, everything, limit=total, offset=0)
    samples = [one.stock for one in found if one.stock.simulated]
    by_id = {one.spool_id: one.spool_id for one in samples}
    by_code = {one.code: one.spool_id for one in samples if one.code is not None}
    by_label = {one.label: one.spool_id for one in samples}

    return {
        one.code: spool_id
        for one in SPOOLS
        if (
            spool_id := by_id.get(spool_id_of(one))
            or by_code.get(one.code)
            or by_label.get(one.label)
        )
        is not None
    }
