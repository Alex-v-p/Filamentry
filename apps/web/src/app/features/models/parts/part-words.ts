/** The words for parts, pieces and plates (D10 "Words"). */
import type { components } from '../../../core/api/generated/api';
import { calendarDate } from '../../../core/format/instant';

type Schemas = components['schemas'];

export type Part = Schemas['PartRow'];
export type PartKind = Schemas['PartKind'];
export type Plate = Schemas['PlateOut'];

export const PURPOSE_CHOICES: { value: PartKind; text: string }[] = [
  { value: 'needed', text: 'Needed' },
  { value: 'test', text: 'Test print' },
  { value: 'optional', text: 'Optional' },
];

export const PURPOSE_TEXT: Record<PartKind, string> = {
  needed: 'Needed',
  test: 'Test print',
  optional: 'Optional',
};

/** Two parts of a model can't share a name, also not in other capitals. */
export function nameKey(name: string): string {
  return name.trim().toLocaleLowerCase();
}

export function countWords(count: number, one: string): string {
  return `${count} ${one}${count === 1 ? '' : 's'}`;
}

export function failedText(finishedAt: string | null): string {
  const date = calendarDate(finishedAt, Date.now(), { weekday: false });

  return date ? `Failed on ${date}` : 'Failed';
}

/** From the confirmed prints only. A number nobody knows is never shown as 0. */
export function partStatus(part: Part): string {
  const good = part.good_pieces;
  const last = (part as Part & { last_result?: string | null }).last_result;
  if (last === 'failed') return 'Last print failed';
  if (last === 'good' && !good) return 'Last print good';
  if (last === 'cancelled') return 'Last print cancelled';
  if (last === 'unknown') return 'Last result unknown';

  if (good !== null && good > 0) {
    return countWords(good, 'good piece');
  }

  if (part.failed_prints > 0) {
    const times =
      part.failed_prints === 1
        ? 'once'
        : part.failed_prints === 2
          ? 'twice'
          : `${part.failed_prints} times`;

    return `Failed ${times}`;
  }

  if (good === null || part.has_unknown_prints) {
    return 'Printed, parts unknown';
  }

  return 'Not printed yet';
}

/** Why a part can't be split, or null. The server checks it again, and more. */
export function splitRefusal(part: Part, plates: number): string | null {
  if (plates < 2) {
    return 'It’s on one plate only';
  }

  const printed = (part.good_pieces ?? 1) > 0 || part.failed_prints > 0 || part.has_unknown_prints;

  return printed ? 'You can’t split a part after a print of it' : null;
}
