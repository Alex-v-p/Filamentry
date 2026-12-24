/** Why the selected spools can't be marked as used up together (H14, D4 criterion 14). */
import type { SpoolRow } from '../data/held-rows';
import { namesText } from '../list/list-sentences';

/**
 * Only reservations show in the list's rows. Every other obstacle comes back from the server when
 * it refuses.
 */
export function usedUpBlockText(selected: readonly SpoolRow[]): string | null {
  const reserved = selected.filter((row) => Number(row.amount.reserved_g) > 0);

  if (!reserved.length) {
    return null;
  }

  const names = namesText(reserved.map((row) => row.spool.label));
  const verb = reserved.length === 1 ? 'is' : 'are';

  return `You can’t mark these as used up: ${names} ${verb} reserved for your plan.`;
}
