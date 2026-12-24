"""Why a spool can't be marked as used up, with what the sentence about it names."""

from decimal import Decimal

from filamentry.filament.schemas_spool import ObstacleOut
from filamentry.spools.administration import CannotBeUsedUp, UsedUpObstacle
from filamentry.spools.free_filament_types import FreeFilament, HeldAs


def obstacle_out(obstacle: CannotBeUsedUp, free: FreeFilament) -> ObstacleOut:
    found = ObstacleOut.model_validate(obstacle)

    if obstacle.obstacle is not UsedUpObstacle.OPEN_RESERVATIONS:
        return found

    # Also a reservation that a later weighing already saw: it is still reserved.
    reservations = [hold for hold in free.holds if hold.held_as is HeldAs.RESERVATION]

    return found.model_copy(
        update={
            "reserved_g": sum((hold.grams or Decimal(0) for hold in reservations), Decimal(0)),
            "plates": list(dict.fromkeys(hold.label for hold in reservations if hold.label)),
        }
    )
