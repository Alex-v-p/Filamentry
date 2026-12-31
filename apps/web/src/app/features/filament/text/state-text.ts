/** The state word and the age of the last weighing (D4, "Where a state shows"). */
import { formatTime } from '../../../core/format/instant';
import { formatWhen, weightAge } from '../../../shared/ui/numbers/times';
import type { AmountOut, LastWeighing } from '../data/filament-types';

export type Certainty = AmountOut['certainty'];

export const STATE_WORDS: Record<Certainty, string> = {
  unknown: 'Unknown',
  probably_empty: 'Probably empty',
  at_most: 'Weigh again',
  rough: 'Rough',
  old_reading: 'Old reading',
  estimated: 'Estimated',
  measured: 'Measured',
};

export interface WeighedFacts {
  certainty: Certainty;

  lastWeighing: LastWeighing | null;

  /** The running print uses it, and it was last weighed before that print started. */
  isBeforeRunningPrint: boolean;
}

export interface TimeFacts {
  nowMs: number;

  /** For a sample spool while `DemoState.usesFullDates()`: a date in place of an age. */
  fullDates: boolean;

  /** Without a connection: when the print was last known to run. */
  offlineSince?: number | null;
}

export interface LastWeighedText {
  /** Null where the place shows no state word. */
  word: string | null;

  detail: string;

  beforeRunningPrint: string | null;
}

/** "today", "2 days ago", or the date. */
function ageText(measuredAt: string, time: TimeFacts): string {
  if (time.fullDates) {
    return formatWhen(measuredAt, time.nowMs, { fullDate: true })!.text;
  }

  return weightAge(measuredAt, time.nowMs)!.text;
}

function detailText(facts: WeighedFacts, time: TimeFacts): string {
  const weighing = facts.lastWeighing;

  if (weighing === null) {
    return 'Never weighed';
  }

  const age = ageText(weighing.measured_at, time);

  if (weighing.empty_weight_missing) {
    return `Weighed ${age}, empty weight missing`;
  }

  // No weight on the scale: the owner typed the grams.
  if (weighing.gross_g === null) {
    return `Entered ${age}`;
  }

  if (weighing.during_print) {
    return `Weighed ${age}, during a print`;
  }

  // A weighing with a guessed empty weight.
  return facts.certainty === 'rough' ? `Weighed ${age}` : age;
}

/** The slot card says it of "the print running now", the list of "this print". */
export function beforePrintText(place: 'list' | 'slot', offlineSince?: number | null): string {
  if (offlineSince) {
    return `before the print running at ${formatTime(new Date(offlineSince).toISOString())}`;
  }

  return place === 'list' ? 'before this print' : 'Before the print running now';
}

/** The "Last weighed" column of the list. */
export function lastWeighedText(facts: WeighedFacts, time: TimeFacts): LastWeighedText {
  return {
    word: STATE_WORDS[facts.certainty],
    detail: detailText(facts, time),
    beforeRunningPrint: facts.isBeforeRunningPrint
      ? beforePrintText('list', time.offlineSince)
      : null,
  };
}

/** The left side of a phone row. An unknown spool says only why it is unknown. */
export function phoneRowStateText(facts: WeighedFacts, time: TimeFacts): LastWeighedText {
  const text = lastWeighedText(facts, time);

  return facts.certainty === 'unknown' ? { ...text, word: null } : text;
}
