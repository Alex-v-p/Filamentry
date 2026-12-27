/** Which rows of "All imports" can be ticked, and where they came from. */
import type { ImportRow } from '../../add/data/import-types';
import { isBeingRead } from '../../add/text/status-words';

export const MOST_TO_REVIEW = 50;

const NEEDS_YOU: readonly ImportRow['status'][] = ['ready', 'question', 'not_read'];

export function needsYou(row: ImportRow): boolean {
  return NEEDS_YOU.includes(row.status);
}

/** A file that is being checked can't be ticked. */
export function canTick(row: ImportRow): boolean {
  return !isBeingRead(row.status);
}

export function sourceWords(row: ImportRow): string {
  if (row.folder_id) {
    return 'From a watched folder';
  }

  return row.device ? `From a ${row.device}` : '';
}
