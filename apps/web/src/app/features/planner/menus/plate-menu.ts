import type { MenuEntry } from '../../../shared/ui/surface';
import type { PlanRow } from '../data/plan-types';

/** The menu of a plate row, by its status (D5, "The menu of a row"). Empty until PL9. */
export function plateMenu(_row: PlanRow): MenuEntry[] {
  return [];
}
