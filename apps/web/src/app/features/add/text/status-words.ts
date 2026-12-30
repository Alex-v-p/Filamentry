import type { StatusKind } from '../../../shared/ui/feedback';
import type { IconName } from '../../../shared/ui/icon/icons';
import { formatGrams } from '../../../core/format/grams';
import { questionTitle } from '../../../shared/adding/question-words';
import type { ImportRow } from '../data/import-types';
import { reasonFor } from './reason-words';

export interface ImportStatusWords {
  word: string;
  kind: StatusKind;
  icon: IconName;
}

const STATUS: Record<ImportRow['status'], ImportStatusWords> = {
  waiting: { word: 'Waiting', kind: 'none', icon: 'clock' },
  checking: { word: 'Checking', kind: 'none', icon: 'clock' },
  ready: { word: 'Ready to review', kind: 'none', icon: 'info' },
  question: { word: 'One question', kind: 'warn', icon: 'q' },
  not_read: { word: 'Kept, not read', kind: 'warn', icon: 'warn' },
  added: { word: 'Added', kind: 'ok', icon: 'check' },
  turned_down: { word: 'Turned down', kind: 'bad', icon: 'x' },
  discarded: { word: 'Discarded', kind: 'none', icon: 'x' },
};

export function statusWords(status: ImportRow['status']): ImportStatusWords {
  return STATUS[status];
}

export function isBeingRead(status: ImportRow['status']): boolean {
  return status === 'waiting' || status === 'checking';
}

/** The "Found" column: plates and estimate, or what is asked. Grams only as the server adds them. */
export function foundWords(row: ImportRow): string {
  if (row.status === 'turned_down' || row.status === 'not_read') {
    return reasonFor(row.reason_code, row).short;
  }

  if (isBeingRead(row.status)) {
    return row.model_id ? 'Original saved. Preview pending.' : 'Reading the file';
  }

  if (row.question) {
    return questionTitle(row.question);
  }

  const found = row.found;

  if (!found) {
    return '';
  }

  if (found.plates === 0) {
    return 'One part, no estimate';
  }

  const plates = `${found.plates} ${found.plates === 1 ? 'plate' : 'plates'}`;
  const grams = formatGrams(found.known_grams);

  if (found.plates_without_grams === found.plates) {
    return `${plates}, no estimate`;
  }

  if (found.plates_without_grams > 0) {
    return `${plates}, ${found.plates_without_grams} without estimate`;
  }

  return grams ? `${plates}, ${grams} estimated` : plates;
}

/** The button of a row in a list; null when there is nothing to open. */
export function rowAction(row: ImportRow): 'Review' | 'Answer' | 'Open' | null {
  if (row.model_id && (isBeingRead(row.status) || row.status === 'question')) {
    return 'Open';
  }

  if (row.status === 'ready' || row.status === 'not_read') {
    return 'Review';
  }

  if (row.status === 'question') {
    return 'Answer';
  }

  return row.status === 'added' && row.model_id ? 'Open' : null;
}
