/**
 * One filament line: what stands in its field, where the number comes from, and what is sent
 * (D6, "Filament lines" and "Weighed during the print"). The server works out every amount, and
 * here it is chosen which one shows. The one exception is `wholePrint`.
 */
import { fromThousandths, toThousandths } from '../../../core/format/decimal';
import { formatGramsAmount } from '../../ui/numbers/amounts';
import { parsePrintGrams, printGramsText } from './print-grams';
import type {
  AddedLine,
  AmountAnswer,
  Choice,
  LeftOut,
  LineAnswer,
  WeighedAnswer,
} from './answers';
import type {
  FormLine,
  Provenance,
  SpoolRef,
  UsageLineRequest,
  UsageLineView,
  WeighingQuestion,
} from './api-types';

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
  lineId?: string;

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

  timedAnswer: 'yes' | 'no' | null;

  /** The untimed default is shown without recording an answer. */
  countedAfter?: WeighingQuestion;
  canKeepTotal?: boolean;
  retainedProvenance?: Provenance;
  retainedTotal?: string | null;
  asksWeighing: boolean;

  /** About the spool that is on the line now, also one that the owner chose. */
  question: WeighingQuestion | null;

  /** The field is only for what came off after the weighing. */
  isAfterOnly: boolean;

  /** Typed or saved grams that aren't about what the field asks now, so they are left out of it. */
  leftOut: LeftOut | null;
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

export function formLineKeys(lines: readonly FormLine[]): string[] {
  return lineKeys(
    lines.map(({ spool, channel }) => ({ spoolId: spool?.spool_id ?? null, channel })),
  );
}

/** The two parts of a line's key without its number. */
export function placeOfKey(key: string): PlaceOfLine {
  const [, spoolId, channel] = /^(.*):([^:]*):\d+$/.exec(key) ?? [];

  return {
    spoolId: !spoolId || spoolId === 'unknown' ? null : spoolId,
    channel: !channel || channel === '-' ? null : Number(channel),
  };
}

/** How many of these lines have the same spool and slot as the one of `key`. */
export function sameLines(key: string, keys: readonly string[]): number {
  const placeOf = (one: string) => one.slice(0, one.lastIndexOf(':'));

  return keys.filter((one) => placeOf(one) === placeOf(key)).length;
}

/**
 * `question`: about the spool that is on the line now. `isEstimateHeld`: grams that were typed for
 * another line may be about this one, so no estimate takes their place.
 */
export function lineState(
  source: LineSource,
  answer: LineAnswer,
  result: Choice | null,
  question: WeighingQuestion | null = questionOfServer(source.server, answer),
  isEstimateHeld = false,
  timedAnswer: 'yes' | 'no' | null = null,
): LineState {
  const { server, saved } = source;
  const isOtherSpool = !isSpoolOf(server, answer);
  const sameReading =
    question?.weigh_in_id || saved?.weigh_in_id
      ? question?.weigh_in_id === saved?.weigh_in_id
      : true;
  const savedWeighed = isOtherSpool || !sameReading ? null : savedAnswer(saved);
  const answered =
    question && answer.weighed?.weighedAt === weighingKey(question) ? answer.weighed.answer : null;
  const countedAfter =
    question?.counted_after && !timedAnswer && savedWeighed === null && answered === null
      ? question
      : undefined;
  if (countedAfter) question = null;
  const spool = answer.spool !== undefined ? answer.spool : server.spool;

  // What was saved before this weighing, or about another one, answers nothing about it.
  const isOldAnswer =
    !!question &&
    savedWeighed !== null &&
    !question.weigh_in_id &&
    (server.question?.weighed_at !== question.weighed_at ||
      !isSavedSince(source.savedAt, question.weighed_at));
  const earlierAnswer = answered ?? (isOldAnswer ? null : savedWeighed);
  const weighed = question
    ? (timedAnswer ?? (question.seen_running && earlierAnswer !== 'unknown' ? 'no' : earlierAnswer))
    : null;
  const isAfterOnly = weighed === 'no';
  const asksAfter = isAfterOnly ? weighingKey(question!) : null;

  // Old grams of the whole print count again once the answer asks for the whole print.
  const isAskedAgain = savedWeighed !== 'no' && (answered === 'yes' || answered === 'unknown');
  const isStaleSaved = isOldAnswer && !isAskedAgain;
  const savedForWhole =
    isAfterOnly && !isOtherSpool && savedWeighed !== 'no' && saved?.grams != null;
  // "At least 6 g" after a weighing that isn't asked about any more says nothing about the whole.
  const isOnlyAfterSaved =
    savedAnswer(saved) === 'no' &&
    saved!.grams === null &&
    (isOtherSpool || !question || timedAnswer === 'yes');
  const isSavedLeftOut = isStaleSaved || isOnlyAfterSaved || savedForWhole;

  const typed = answer.amount?.grams;
  const isFitting =
    !!answer.amount && isAboutThis(answer.amount, server, question, weighed, asksAfter);
  const isTyped = typed !== undefined && isFitting;
  const updatingWhole =
    isAfterOnly && savedWeighed === 'no' && answer.amount?.after === null && typed !== undefined;
  const leftOutTyped = !isFitting && !updatingWhole ? leftOutOf(answer.amount) : null;
  const leftOut = leftOutTyped ?? (isSavedLeftOut && !isTyped ? oldGrams(saved!) : null);

  // An estimate in place of what the owner typed or saved would look like the answer.
  const filled =
    leftOut || isSavedLeftOut
      ? NOTHING
      : filledIn(source, result, {
          isOtherSpool,
          isAfterOnly,
          savedAfterG: savedWeighed === 'no' ? saved!.after_weigh_in_g : null,
          measuredG: weighed === 'yes' ? question!.first_part_g : null,
          isJustAnswered: answered !== null,
          isEstimateHeld,
        });
  const grams = isTyped ? typed : filled.grams;
  const isSavedUnknown =
    !!saved && saved.grams === null && !isAfterOnly && !leftOut && !isSavedLeftOut;
  const isMeasuredNow =
    server.origin === 'measured' || (answered === 'yes' && question!.first_part_g !== null);
  const isUnknown = chosenUnknown(answer.amount, asksAfter) ?? (isSavedUnknown && !isMeasuredNow);
  const note = isTyped ? (grams ? 'Entered by you' : null) : filled.note;

  return {
    key: source.key,
    lineId: server.line_id ?? answer.lineId,
    spool,
    channel: server.channel,
    isAdded: false,
    grams: isUnknown ? '' : grams,
    isUnknown,
    note,
    isSlicerValue: !isUnknown && !isTyped && filled.isSlicerValue,
    weighed,
    timedAnswer,
    countedAfter,
    retainedProvenance: savedForWhole && !leftOutTyped ? saved?.provenance : undefined,
    canKeepTotal:
      (!!savedForWhole && !leftOutTyped) ||
      (timedAnswer === 'no' &&
        answer.amount?.after === null &&
        typed !== undefined &&
        !parsePrintGrams(typed).problem &&
        !isOtherSpool &&
        (answer.amount.stay ?? null) === stayOf(server)),
    retainedTotal: isAfterOnly
      ? answer.amount?.after === null && typed !== undefined
        ? parsePrintGrams(typed).value
        : (answer.amount?.whole ?? saved?.grams ?? null)
      : null,
    asksWeighing: !!question,
    question,
    isAfterOnly,
    leftOut,
  };
}

/** Whether the line still has the spool that the server put on it. */
export function isSpoolOf(server: FormLine, answer: LineAnswer): boolean {
  return answer.spool === undefined || answer.spool?.spool_id === server.spool?.spool_id;
}

/** The server's own question is about the spool that it named. */
function questionOfServer(server: FormLine, answer: LineAnswer): WeighingQuestion | null {
  return isSpoolOf(server, answer) ? (server.question ?? null) : null;
}

/** The server knows nothing about a line that the owner added, except about its weighing. */
export function addedLineState(
  added: AddedLine,
  question: WeighingQuestion | null,
  timedAnswer: 'yes' | 'no' | null = null,
): LineState {
  const source: LineSource = {
    key: added.id,
    server: {
      spool: added.spool,
      line_id: added.id,
      channel: added.channel ?? null,
      shape_not_checked: false,
      waste_missing: false,
    },
    saved: null,
    savedAt: null,
    estimateProvenance: null,
  };

  return { ...lineState(source, added, null, question, false, timedAnswer), isAdded: true };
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

interface FillingRules {
  isOtherSpool: boolean;

  isAfterOnly: boolean;

  /** What was saved as used after the weighing that is asked about. */
  savedAfterG: string | null;

  /** After "Yes": what that weighing showed for the whole print. */
  measuredG: string | null;

  /** The question about the weighing was answered in this form. */
  isJustAnswered: boolean;

  isEstimateHeld: boolean;
}

function filledIn(
  { server, saved }: LineSource,
  result: Choice | null,
  {
    isOtherSpool,
    isAfterOnly,
    savedAfterG,
    measuredG,
    isJustAnswered,
    isEstimateHeld,
  }: FillingRules,
): FilledIn {
  const entered = (grams: string | null | undefined, note: string): FilledIn =>
    grams ? { grams: printGramsText(grams), note, isSlicerValue: false } : NOTHING;

  // The estimate is for the whole print, so it is left out after "No".
  if (isAfterOnly) {
    return entered(savedAfterG, 'Entered by you. Only this comes off.');
  }

  if (saved?.grams && saved.provenance === 'manual') {
    return entered(saved.grams, 'Entered by you');
  }

  if (server.origin === 'measured' && !isOtherSpool) {
    return entered(server.suggested_g, 'Measured');
  }

  // Before an estimate, also a saved one, but never in place of what the owner entered.
  const isEnteredBefore = !!saved?.grams && (saved.provenance === 'manual' || !isJustAnswered);

  if (measuredG && !isEnteredBefore) {
    return entered(measuredG, 'Measured');
  }

  if (saved?.grams) {
    const estimate = !['manual', 'measured'].includes(saved.provenance);
    if (estimate && result !== 'good') {
      return NOTHING;
    }
    return estimate
      ? slicerValue(server, saved.grams)
      : entered(saved.grams, saved.provenance === 'measured' ? 'Measured' : 'Entered by you');
  }

  // The estimate is of the print, so it stays when the owner names another spool.
  const estimate = server.estimate_g ?? (isOtherSpool ? null : server.suggested_g);

  if (result === 'good' && estimate && !isEstimateHeld) {
    return slicerValue(server, estimate);
  }

  return { ...NOTHING, note: EMPTY_BECAUSE[server.empty_because ?? ''] ?? null };
}

function slicerValue(server: FormLine, grams: string): FilledIn {
  const source =
    server.origin === 'typed' || server.provenance === 'predicted'
      ? 'Plate estimate'
      : 'Estimated by the slicer';
  const mark = server.shape_not_checked ? '. Shape not checked' : '';

  return {
    grams: printGramsText(grams),
    note: `${source}${mark}`,
    isSlicerValue: true,
  };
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

/** New questions use the ledger identity. Old servers exposed only a clock time. */
export function weighingKey(question: WeighingQuestion): string {
  return question.weigh_in_id ?? question.weighed_at;
}

function isSavedSince(savedAt: string | null, weighedAt: string): boolean {
  return savedAt !== null && Date.parse(savedAt) >= Date.parse(weighedAt);
}

/** Which swap a line is part of; null for a line that had its slot the whole print. */
export function stayOf({ in_slot_from, in_slot_until }: FormLine): string | null {
  return in_slot_from || in_slot_until ? `${in_slot_from ?? ''}/${in_slot_until ?? ''}` : null;
}

/** Whether typed grams answer what the field asks now (D6, "Prints to confirm"). */
function isAboutThis(
  amount: AmountAnswer,
  server: FormLine,
  question: WeighingQuestion | null,
  weighed: WeighedAnswer | null,
  asksAfter: string | null,
): boolean {
  if ((amount.stay ?? null) !== stayOf(server) || amount.after !== asksAfter) {
    return false;
  }

  // A question that came in after the typing has to be answered first.
  return !question || weighed !== null || amount.asked === weighingKey(question);
}

/** The typed grams that stay readable under the field. */
export function leftOutOf(amount: AmountAnswer | undefined): LeftOut | null {
  // "Don't know yet" that was chosen over these very grams took their place.
  const isReplaced = amount?.isUnknown && amount.unknownAfter === undefined;

  if (!amount?.grams?.trim() || isReplaced) {
    return null;
  }

  return { grams: amount.grams, after: amount.after };
}

/** Undefined: "Don't know yet" says nothing about what is asked now. */
function chosenUnknown(
  amount: AmountAnswer | undefined,
  asksAfter: string | null,
): boolean | undefined {
  if (!amount) {
    return undefined;
  }

  const about = amount.unknownAfter !== undefined ? amount.unknownAfter : amount.after;

  return about === asksAfter ? amount.isUnknown : undefined;
}

/** What the owner entered then: after "No" only what came after, else the whole print. */
function oldGrams(saved: UsageLineView): LeftOut | null {
  const isAfterOnly = savedAnswer(saved) === 'no';
  const grams = isAfterOnly ? saved.after_weigh_in_g : saved.grams;

  if (grams === null) {
    return null;
  }

  return { grams: printGramsText(grams), after: isAfterOnly ? 'earlier' : null };
}

/** The line as it is saved. `source` is null for a line that the owner added. */
export function usageLine(state: LineState, source: LineSource | null): UsageLineRequest {
  const typed = state.isUnknown ? null : parsePrintGrams(state.grams).value;
  const line = {
    spool_id: state.spool?.spool_id ?? null,
    channel: state.channel,
    grams: typed,
    provenance: provenanceOf(state, source),
  } as UsageLineRequest;

  if (!source) Object.assign(line, { add: true });
  if (state.lineId) {
    line.line_id = state.lineId;
  }

  if (state.weighed === null) return line;
  if (state.question?.weigh_in_id) line.weigh_in_id = state.question.weigh_in_id;
  line.part_after_unknown = false;
  line.after_weigh_in_g = null;
  if (state.weighed === 'yes') {
    line.after_weigh_in_g = '0';
  } else if (state.weighed === 'unknown') {
    line.part_after_unknown = true;
  } else if (state.weighed === 'no') {
    // "Don't know yet" for what came after is the same as "I don't know".
    if (typed === null) {
      line.grams = state.retainedTotal ?? null;
      if (state.retainedProvenance && line.grams === source?.saved?.grams) {
        line.provenance = state.retainedProvenance;
      }
      line.part_after_unknown = true;
    } else {
      line.after_weigh_in_g = typed;
      line.grams =
        wholePrint(state.question?.first_part_g ?? null, typed) ?? state.retainedTotal ?? null;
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
    // ASSUMPTION(measured-chosen-spool): the save only compares a measured figure with the spools
    // it knew before the save, and refuses it for one that the owner chose. Until the API checks
    // against the lines that are sent, such a figure goes as typed.
    const isKnownSpool = !!state.spool && state.spool.spool_id === source?.server.spool?.spool_id;

    return isKnownSpool ? 'measured' : 'manual';
  }

  if (state.isSlicerValue) {
    return (
      (source?.saved?.grams ? source.saved.provenance : null) ??
      source?.server.provenance ??
      source?.estimateProvenance ??
      'slicer'
    );
  }

  return 'manual';
}

/** "4 g", for the sentences that quote what is in a field. */
export function gramsLabel(grams: string | null): string {
  return formatGramsAmount(grams, 'used') ?? 'Unknown';
}
