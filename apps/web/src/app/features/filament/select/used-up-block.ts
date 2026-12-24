/** Why the selected spools can't be marked as used up together (H14, D4 criterion 14). */
import type { SpoolRow } from '../data/held-rows';
import { usedUpReason } from '../forms/used-up';
import { namesText } from '../list/list-sentences';

/** Reservations first, with every spool that has one; else the first spool that can't. */
export function usedUpBlockText(selected: readonly SpoolRow[]): string | null {
  const blocked = selected.filter((row) => row.cannot_be_used_up);

  if (!blocked.length) {
    return null;
  }

  const reserved = blocked.filter((row) => row.cannot_be_used_up!.obstacle === 'open_reservations');

  if (reserved.length > 1) {
    const names = namesText(reserved.map((row) => row.spool.label));

    return `You can’t mark these as used up: ${names} are reserved for your plan.`;
  }

  if (reserved.length === 1) {
    return `You can’t mark ${reserved[0].spool.label} as used up: it’s reserved for your plan.`;
  }

  const [first] = blocked;
  const reason = usedUpReason(first.cannot_be_used_up!);

  return `You can’t mark ${first.spool.label} as used up: ${lowerFirst(reason)}`;
}

function lowerFirst(text: string): string {
  return text.charAt(0).toLowerCase() + text.slice(1);
}
