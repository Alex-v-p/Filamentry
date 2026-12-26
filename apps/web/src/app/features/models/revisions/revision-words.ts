import { formatWhen } from '../../../shared/ui/numbers';
import type { Revision } from '../data/model-types';
import { plateGramsText, printsText } from '../data/model-words';

/** "Added Mon 12 Jan, 1 print, PETG". Confirmed prints only; no material without a print. */
export function revisionLine(revision: Revision, nowMs: number): string {
  const added = formatWhen(revision.added_at, nowMs)?.text;
  const parts = [added ? `Added ${added}` : 'Added date unknown'];
  const prints = revision.prints;

  if (prints > 0) {
    parts.push(printsText(prints), revision.last_print_material ?? 'material unknown');
  }

  return parts.join(', ');
}

/** The note, or what the plates of the revision are when it has none. */
export function revisionNote(revision: Revision): string | null {
  if (revision.note) {
    return revision.note;
  }

  const plates = revision.plates;

  return plates ? `${plates.count} plates, ${plateGramsText(plates.grams)}` : null;
}

export type RevisionFilter = 'all' | 'fits';

export const FIRST_SHOWN = 4;

export const FOLDED_FROM = 5;

export function shownRevisions(
  revisions: readonly Revision[],
  filter: RevisionFilter,
  isOpen: boolean,
): { shown: Revision[]; hidden: number } {
  const matching = revisions.filter((one) => filter === 'all' || one.status === 'fits');
  const shown = isOpen ? matching : matching.slice(0, FIRST_SHOWN);

  return { shown, hidden: matching.length - shown.length };
}
