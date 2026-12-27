/**
 * What the owner chose and typed in the drawer. The server works out everything from it; nothing
 * here computes grams or a state.
 */
import { parseDuration } from '../../../shared/ui/forms/values/duration-text';
import { parseGrams } from '../../../shared/ui/forms/values/grams-text';
import { formatGramsAmount, formatPrintTime } from '../../../shared/ui/numbers';
import { gramsMistake, timeMistake } from '../../../shared/estimate/estimate-values';
import type { LineWish, PrintAgain, PrintWish } from './print-types';

export interface TypedLine {
  grams: string;

  notUsed: boolean;
}

export interface TypedTime {
  hours: string;

  minutes: string;
}

export interface Choices {
  revisionId: string | null;

  copies: number;

  /** Null: every plate. */
  plateIds: string[] | null;

  fileId: string | null;

  /** By line, see `lineKey`. */
  spools: Record<string, string>;

  approved: Record<string, boolean>;

  typed: Record<string, TypedLine>;

  /** By plate, see `plateKey`. */
  times: Record<string, TypedTime>;

  /** Colours the owner added to a plate without a slice: their channel numbers. */
  added: Record<string, number[]>;
}

export const MOST_COPIES = 99;

export function plateKey(plateId: string | null): string {
  return plateId ?? '';
}

export function lineKey(plateId: string | null, channel: number): string {
  return `${plateKey(plateId)}:${channel}`;
}

export function startChoices(query: Readonly<Record<string, string>>): Choices {
  const copies = Number(query['copies']);

  return {
    revisionId: query['rev'] ?? null,
    copies: Number.isInteger(copies) && copies >= 1 && copies <= MOST_COPIES ? copies : 1,
    plateIds: null,
    fileId: null,
    spools: {},
    approved: {},
    typed: {},
    times: {},
    added: {},
  };
}

/** The channels of one plate that the form shows: the answer's, else one, and the added ones. */
export function channelsOf(choices: Choices, plate: PrintAgain['plates'][number]): number[] {
  const known = plate.lines.map((line) => line.channel);
  const added = choices.added[plateKey(plate.plate_id)] ?? [];
  const typed = Object.keys(choices.typed)
    .filter((key) => key.startsWith(`${plateKey(plate.plate_id)}:`))
    .map((key) => Number(key.split(':')[1]));
  const all = [...new Set([...known, ...typed, ...added])];

  // A plate without any figures has one filament, so that a spool can be chosen for it.
  return (all.length > 0 ? all : [1]).sort((first, second) => first - second);
}

function typedGrams(line: TypedLine): string | null {
  return gramsMistake({ colour: { channel: 1 }, grams: line.grams, isUsed: true, isAdded: false })
    ? null
    : parseGrams(line.grams).value;
}

/** Null: empty or wrong, so unknown. */
export function typedSeconds(time: TypedTime): number | null {
  if (
    timeMistake({ key: '', lines: [], ...time }) ||
    (!time.hours.trim() && !time.minutes.trim())
  ) {
    return null;
  }

  return parseDuration(time).value;
}

export function wishOf(choices: Choices, answer: PrintAgain | null): PrintWish {
  const keys = new Set([
    ...Object.keys(choices.spools),
    ...Object.keys(choices.approved),
    ...Object.keys(choices.typed),
  ]);

  // A line that the answer doesn't have yet is named, so that the server offers spools for it.
  for (const plate of answer?.plates ?? []) {
    if (plate.figures === null) {
      for (const channel of channelsOf(choices, plate)) {
        // Also when the answer has it now, else the next request would leave it out again.
        keys.add(lineKey(plate.plate_id, channel));
      }
    }
  }

  const lines: LineWish[] = [...keys].sort().map((key) => {
    const [plate, channel] = key.split(':');
    const typed = choices.typed[key];
    const notUsed = typed?.notUsed ?? false;

    return {
      plate_id: plate || null,
      channel: Number(channel),
      spool_id: choices.spools[key] ?? null,
      is_approved: choices.approved[key] ?? false,
      is_typed: typed !== undefined,
      grams: typed && !notUsed ? typedGrams(typed) : null,
      not_used: notUsed,
    };
  });

  return {
    revision_id: choices.revisionId,
    plate_ids: choices.plateIds,
    copies: choices.copies,
    file_id: choices.fileId,
    lines,
    times: Object.entries(choices.times).map(([plate, time]) => ({
      plate_id: plate || null,
      duration_s: typedSeconds(time),
    })),
  };
}

export function hasTypedFigures(choices: Choices): boolean {
  return (
    Object.values(choices.typed).some((line) => line.notUsed || line.grams.trim() !== '') ||
    Object.values(choices.times).some(
      (time) => time.hours.trim() !== '' || time.minutes.trim() !== '',
    )
  );
}

/** A mistake in a field: nothing is saved or added while there is one. */
export function hasMistake(choices: Choices): boolean {
  return (
    Object.values(choices.typed).some(
      (line) =>
        !line.notUsed &&
        gramsMistake({
          colour: { channel: 1 },
          grams: line.grams,
          isUsed: true,
          isAdded: false,
        }) !== '',
    ) ||
    Object.values(choices.times).some((time) => timeMistake({ key: '', lines: [], ...time }) !== '')
  );
}

function same(first: unknown, second: unknown): boolean {
  return JSON.stringify(first) === JSON.stringify(second);
}

/**
 * The sentence of the closing question; null when nothing is different from how the drawer opened.
 * `names` are what the page shows for the chosen spool and revision.
 */
export function closingSentence(
  choices: Choices,
  started: Choices,
  names: { revision: string; spool: string | null },
): string | null {
  const chosen: string[] = [];
  const isApproved = Object.values(choices.approved).some(Boolean);

  if (choices.copies !== started.copies) {
    chosen.push(`your choice of ${choices.copies} ${choices.copies === 1 ? 'copy' : 'copies'}`);
  }

  if (!same(choices.plateIds, started.plateIds)) {
    chosen.push('your choice of plates');
  }

  if (choices.revisionId !== started.revisionId) {
    chosen.push(`your choice of revision ${names.revision}`);
  }

  if (choices.fileId !== started.fileId) {
    chosen.push('your choice of file');
  }

  if (!same(choices.spools, started.spools) && !isApproved) {
    chosen.push(names.spool ? `your choice of ${names.spool}` : 'your choice of spool');
  }

  if (isApproved) {
    chosen.push('your OK for another filament');
  }

  const choice =
    chosen.length === 0
      ? ''
      : chosen.length === 1
        ? `${capital(chosen[0])} isn’t in your plan yet`
        : 'Your choices for this print aren’t in your plan yet';

  if (hasTypedFigures(choices)) {
    const figures = `${typedWords(choices)} for revision ${names.revision} aren’t saved.`;

    return choice ? `${figures} ${choice} and isn’t kept.` : figures;
  }

  const isTouched = !same(choices.typed, started.typed) || !same(choices.added, started.added);

  if (choice) {
    return `${choice}.`;
  }

  return isTouched ? 'Your changes to this print aren’t in your plan yet.' : null;
}

/** "12.70 g and 52 min", of what is typed. */
function typedWords(choices: Choices): string {
  const parts = [
    ...Object.values(choices.typed)
      .filter((line) => !line.notUsed)
      .map((line) => formatGramsAmount(typedGrams(line), 'exact')),
    ...Object.values(choices.times).map((time) => formatPrintTime(typedSeconds(time))),
  ].filter((part): part is string => !!part);

  return parts.length > 0 ? parts.join(' and ') : 'The figures';
}

function capital(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}
