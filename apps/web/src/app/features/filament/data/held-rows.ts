/**
 * Order and rows stay while someone looks: a refresh changes the figures where they stand, a spool
 * that stops matching a filter stays, and a new one comes where the server puts it.
 */
import type { FilamentList } from './filament-types';

export type SpoolRow = FilamentList['items'][number];

/**
 * `previous` are the ids on screen. `everything` are the rows without the filters, which say what a
 * row that no longer matches holds now; one that isn't there any more goes.
 */
export function heldRows(
  previous: readonly string[],
  answer: readonly SpoolRow[],
  everything: readonly SpoolRow[],
): SpoolRow[] {
  const byId = new Map([...everything, ...answer].map((row) => [row.spool.id, row]));
  const held = previous.filter((id) => byId.has(id));
  let after = -1;

  for (const row of answer) {
    const at = held.indexOf(row.spool.id);

    if (at >= 0) {
      after = at;
    } else {
      after += 1;
      held.splice(after, 0, row.spool.id);
    }
  }

  return held.map((id) => byId.get(id)!);
}
