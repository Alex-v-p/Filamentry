/** The sentences for the codes of the server (D2), one table per kind of code. */
import { fromThousandths, toThousandths } from '../../../core/format/decimal';
import type { StatusKind } from '../../../shared/ui/feedback';
import type { IconName } from '../../../shared/ui/icon/icons';
import { sizeText } from '../../../shared/viewer/size-text';
import type { ModelPageView, ReasonCode, Revision, SizeView } from './model-types';

export interface StatusWords {
  kind: StatusKind;

  icon: IconName;

  words: string;
}

export const REVISION_STATUS: Record<Revision['status'], StatusWords> = {
  fits: { kind: 'ok', icon: 'check', words: 'Fits' },
  poor_fit: { kind: 'warn', icon: 'warn', words: 'Poor fit' },
  print_failed: { kind: 'bad', icon: 'x', words: 'Print failed' },
  not_checked: { kind: 'none', icon: 'clock', words: 'Not checked' },
};

/** Why deleting a revision isn't possible now. */
export const DELETE_REASONS: Partial<Record<ReasonCode, string>> = {
  has_prints: 'This revision has prints, so it stays.',
  printing_now: 'It’s printing now. Delete it when the print is done.',
  planned: 'It’s in your plan. Take it out first.',
  last_revision: 'This is the only revision, so it stays.',
  no_revision: 'No revision yet.',
};

/** Why "Print again" or "Plan a print" isn't possible now. */
export const PRINT_REASONS: Partial<Record<ReasonCode, string>> = {
  archived: 'Put it back in your library first.',
  no_revision: 'Add a file first.',
  no_file: 'Add a file first.',
};

/** Why archiving isn't possible now. */
export const ARCHIVE_REASONS: Partial<Record<ReasonCode, string>> = {
  printing_now: 'It’s printing now. Archive it when the print is done.',
  planned: 'It’s in your plan. Take it out first.',
};

/** "Print again" after a good print, else "Plan a print"; another revision in view is named. */
export function printButtonText(page: ModelPageView): string | null {
  const shown = page.revisions.find((revision) => revision.id === page.shown);
  const inUse = page.revisions.find((revision) => revision.id === page.in_use);
  const isOther = shown && inUse && shown.id !== inUse.id;

  if (page.button === 'print_again') {
    return isOther ? `Print revision ${inUse.label} again` : 'Print again';
  }

  if (page.button === 'plan_a_print') {
    return isOther ? `Plan revision ${inUse.label}` : 'Plan a print';
  }

  return null;
}

const UNIT_WORDS: Record<string, string> = { mm: 'mm', cm: 'cm', inch: 'inches' };

export interface SizeWords {
  value: string;

  /** The line under it: where the size comes from. */
  note: string | null;
}

/** "25 × 27 × 12 mm"; two plates give both, three or more the largest (D2, "Layout"). */
export function sizeWords(size: SizeView | null, setOn: string | null): SizeWords {
  if (!size?.value) {
    return { value: 'Unknown', note: null };
  }

  const plates = size.per_plate.map((plate) => sizeText(sidesOf(plate)));

  if (size.per_plate.length === 2) {
    return { value: plates.join(' and ').replace(' mm and ', ' and '), note: 'Per plate' };
  }

  if (size.per_plate.length > 2) {
    const largest = sizeText(sidesOf(size.value));

    return { value: `${size.per_plate.length} plates, largest ${largest}`, note: null };
  }

  return { value: sizeText(sidesOf(size.value)), note: originNote(size, setOn) };
}

export function sidesOf(size: { x: string; y: string; z: string }): number[] {
  return [Number(size.x), Number(size.y), Number(size.z)];
}

function originNote(size: SizeView, setOn: string | null): string | null {
  switch (size.origin) {
    case 'assumed_mm':
      return 'Assumed mm, the file has no unit';
    case 'set_by_you':
      return setOn ? `Unit set by you on ${setOn}` : 'Unit set by you';
    case 'measured':
      return setOn ? `Measured by you on ${setOn}` : 'Measured by you';
    default:
      return null;
  }
}

/** "12.50 g" from an exact decimal; "at least" when a plate is missing. */
export function plateGramsText(grams: { known_g: string | null; is_complete: boolean }): string {
  const thousandths = toThousandths(grams.known_g);

  if (thousandths === null) {
    return 'grams unknown';
  }

  const amount = `${fromThousandths(thousandths, 2)} g`;

  return grams.is_complete ? amount : `at least ${amount}`;
}

export function printsText(count: number): string {
  return count === 1 ? '1 print' : `${count} prints`;
}

export function unitWords(unit: string): string {
  return UNIT_WORDS[unit] ?? unit;
}
