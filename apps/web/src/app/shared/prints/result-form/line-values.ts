/**
 * One filament line: what stands in its field, where the number comes from, and what is sent
 * (D6, "Filament lines" and "Weighed during the print"). The server works out every amount, and
 * here it is chosen which one shows. The one exception is `wholePrint`.
 */
import { fromThousandths, toThousandths } from '../../../core/format/decimal';
import { formatGramsAmount } from '../../ui/numbers/amounts';
import { gramsText, parseGrams } from '../../ui/forms';
import type { AddedLine, Choice, LineAnswer, WeighedAnswer } from './answers';
import type { FormLine, Provenance, SpoolRef, UsageLineRequest, UsageLineView } from './api-types';

/** What the server knows about one line. */
export interface LineSource {
  key: string;

  server: FormLine;

  /** What the owner saved for this line before, counted or not. */
  saved: UsageLineView | null;

  /** When that was saved; null when nobody says. */
  savedAt: string | null;

  /** Of the estimate, which the server gives per spool; null when it says nothing. */
  estimateProvenance: Provenance | null;
}

export interface LineState {
  key: string;

  spool: SpoolRef | null;

  channel: number | null;

  isAdded: boolean;

  /** What is in the field. */
  grams: string;

  isUnknown: boolean;

  /** "Estimated by the slicer", "Measured", "Entered by you", or why the field is empty. */
  note: string | null;

  isSlicerValue: boolean;

  /** The question about a weighing, and the answer that is on. */
  weighed: WeighedAnswer | null;

  asksWeighing: boolean;

  /** The field is only for what came off after the weighing. */
  isAfterOnly: boolean;

  /** Typed or saved grams that aren't about what the field asks now, so they are left out of it. */
  leftOut: LeftOut | null;
}

export interface LeftOut {
  grams: string;

  /**
   * Null: they were for the whole print. Else what came after the weighing of that moment, or after
   * an 'earlier' one of which only saved grams are left.
   */
  after: string | null;
}

interface PlaceOfLine {
  spoolId: string | null;

  channel: number | null;
}

/**
 * A key per line that stays the same when the form reads its facts again. The server can send
 * several unknown spools without a slot, one per colour of the plate, so equal ones are numbered.
 */
export function lineKeys(places: readonly PlaceOfLine[]): string[] {
  const seen = new Map<string, number>();

  return places.map(({ spoolId, channel }) => {
    const place = `${spoolId ?? 'unknown'}:${channel ?? '-'}`;
    const number = (seen.get(place) ?? 0) + 1;

    seen.set(place, number);

    return `${place}:${number}`;
  });
}

export function lineState(
  source: LineSource,
  answer: LineAnswer,
  result: Choice | null,
): LineState {
  const { server, saved } = source;
  const spool = answer.spool !== undefined ? answer.spool : server.spool;
  const isOtherSpool =
    answer.spool !== undefined && answer.spool?.spool_id !== server.spool?.spool_id;

  // Nobody asked about a spool that the owner chose himself.
  const question = isOtherSpool ? null : (server.question ?? null);
  const answered =
    question && answer.weighed?.weighedAt === question.weighed_at ? answer.weighed.answer : null;
  // What was saved before this weighing answers nothing about it.
  const isOldAnswer =
    !!question && savedAnswer(saved) !== null && !isSavedSince(source.savedAt, question.weighed_at);
  const weighed = question
    ? (answered ??
      (isOldAnswer ? null : savedAnswer(saved)) ??
      (question.seen_running ? 'no' : null))
    : null;
  const isAfterOnly = weighed === 'no';

  // Another weighing, or none any more, can have come in since the grams were typed.
  const asksAfter = isAfterOnly ? question!.weighed_at : null;
  const amount = answer.amount?.after === asksAfter ? answer.amount : undefined;
  const leftOutTyped =
    answer.amount && !amount && !answer.amount.isUnknown && answer.amount.grams?.trim()
      ? { grams: answer.amount.grams, after: answer.amount.after }
      : null;
  const isAnsweredAnew = amount?.grams !== undefined || !!amount?.isUnknown;
  const leftOut = leftOutTyped ?? (isOldAnswer && !isAnsweredAnew ? oldGrams(saved!) : null);

  // An estimate in place of what the owner typed or saved would look like the answer.
  const filled =
    leftOut || isOldAnswer ? NOTHING : filledIn(source, result, isAfterOnly, isOtherSpool);
  const grams = amount?.grams ?? filled.grams;
  const isSavedUnknown =
    !!saved && saved.grams === null && !isAfterOnly && !leftOut && !isOldAnswer;
  const isUnknown = amount?.isUnknown ?? isSavedUnknown;
  const isTyped = amount?.grams !== undefined;
  const note = isTyped ? (grams ? 'Entered by you' : null) : filled.note;

  return {
    key: source.key,
    spool,
    channel: server.channel,
    isAdded: false,
    grams: isUnknown ? '' : grams,
    isUnknown,
    note,
    isSlicerValue: !isUnknown && !isTyped && filled.isSlicerValue,
    weighed,
    asksWeighing: !!question,
    isAfterOnly,
    leftOut,
  };
}

export function addedLineState(added: AddedLine): LineState {
  return {
    key: added.id,
    spool: added.spool,
    channel: null,
    isAdded: true,
    grams: added.isUnknown ? '' : added.grams,
    isUnknown: added.isUnknown,
    note: added.grams && !added.isUnknown ? 'Entered by you' : null,
    isSlicerValue: false,
    weighed: null,
    asksWeighing: false,
    isAfterOnly: false,
    leftOut: null,
  };
}

interface FilledIn {
  grams: string;

  note: string | null;

  isSlicerValue: boolean;
}

const NOTHING: FilledIn = { grams: '', note: null, isSlicerValue: false };

const EMPTY_BECAUSE: Partial<Record<string, string>> = {
  estimate_old: 'The estimate is old, so it isn’t filled in.',
  not_confirmed: 'The estimate from the .gcode was never confirmed.',
};

function filledIn(
  { server, saved }: LineSource,
  result: Choice | null,
  isAfterOnly: boolean,
  isOtherSpool: boolean,
): FilledIn {
  const entered = (grams: string | null | undefined, note: string): FilledIn =>
    grams ? { grams: gramsText(grams), note, isSlicerValue: false } : NOTHING;

  // The estimate is for the whole print, so it is left out after "No".
  if (isAfterOnly) {
    return entered(saved?.after_weigh_in_g, 'Entered by you. Only this comes off.');
  }

  // A weighing that measured the print goes before everything; it says nothing of another spool.
  if (server.origin === 'measured' && !isOtherSpool) {
    return entered(server.suggested_g, 'Measured');
  }

  if (saved?.grams) {
    return server.origin === 'slicer'
      ? slicerValue(server, saved.grams)
      : entered(saved.grams, 'Entered by you');
  }

  // The estimate is of the print, so it stays when the owner names another spool.
  const estimate = server.estimate_g ?? (isOtherSpool ? null : server.suggested_g);

  if (result === 'good' && estimate) {
    return slicerValue(server, estimate);
  }

  return { ...NOTHING, note: EMPTY_BECAUSE[server.empty_because ?? ''] ?? null };
}

function slicerValue(server: FormLine, grams: string): FilledIn {
  const mark = server.shape_not_checked ? '. Shape not checked' : '';

  return { grams: gramsText(grams), note: `Estimated by the slicer${mark}`, isSlicerValue: true };
}

function savedAnswer(saved: UsageLineView | null): WeighedAnswer | null {
  if (!saved) {
    return null;
  }

  if (saved.part_after_unknown) {
    return 'unknown';
  }

  if (saved.after_weigh_in_g === null) {
    return null;
  }

  return toThousandths(saved.after_weigh_in_g) === 0n ? 'yes' : 'no';
}

function isSavedSince(savedAt: string | null, weighedAt: string): boolean {
  return savedAt !== null && Date.parse(savedAt) >= Date.parse(weighedAt);
}

/** What the owner entered then: after "No" only what came after, else the whole print. */
function oldGrams(saved: UsageLineView): LeftOut | null {
  const isAfterOnly = savedAnswer(saved) === 'no';
  const grams = isAfterOnly ? saved.after_weigh_in_g : saved.grams;

  if (grams === null) {
    return null;
  }

  return { grams: gramsText(grams), after: isAfterOnly ? 'earlier' : null };
}

/** The line as it is saved. `source` is null for a line that the owner added. */
export function usageLine(state: LineState, source: LineSource | null): UsageLineRequest {
  const typed = state.isUnknown ? null : parseGrams(state.grams).value;
  const line: UsageLineRequest = {
    spool_id: state.spool?.spool_id ?? null,
    channel: state.channel,
    grams: typed,
    provenance: provenanceOf(state, source),
    after_weigh_in_g: null,
    part_after_unknown: false,
  };

  if (state.weighed === 'yes') {
    line.after_weigh_in_g = '0';
  } else if (state.weighed === 'unknown') {
    line.part_after_unknown = true;
  } else if (state.weighed === 'no') {
    // "Don't know yet" for what came after is the same as "I don't know".
    if (typed === null) {
      line.part_after_unknown = true;
    } else {
      line.after_weigh_in_g = typed;
      line.grams = wholePrint(source?.server.question?.first_part_g ?? null, typed);
      line.provenance = 'manual';
    }
  }

  return line;
}

/**
 * What it used before the weighing plus what came after; unknown when the first part is.
 *
 * ASSUMPTION(whole-print-total): the page adds this up itself, against its own rule that the server
 * works out every amount. The API has no answer with this total, and without it the server stores
 * "at least" what came after.
 */
export function wholePrint(firstPartG: string | null, afterG: string): string | null {
  const first = toThousandths(firstPartG);
  const after = toThousandths(afterG);

  if (first === null || after === null) {
    return null;
  }

  // Without zeros at the end, as the other grams are written.
  return fromThousandths(first + after, 3).replace(/\.?0+$/, '');
}

function provenanceOf(state: LineState, source: LineSource | null): Provenance {
  if (state.note === 'Measured') {
    return 'measured';
  }

  if (state.isSlicerValue) {
    return source?.saved?.provenance ?? source?.estimateProvenance ?? 'slicer';
  }

  return 'manual';
}

/** "4 g", for the sentences that quote what is in a field. */
export function gramsLabel(grams: string | null): string {
  return formatGramsAmount(grams, 'used') ?? 'Unknown';
}
