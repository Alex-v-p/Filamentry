/** The words of every kind of line of "What went on and off" (H40). */
import type { components } from '../../../core/api/generated/api';
import { toThousandths } from '../../../core/format/decimal';
import { exactGrams } from '../text/amount-text';

export type HistoryLine = components['schemas']['HistoryLineOut'];

export type HistoryHold = components['schemas']['HoldOut'];

export interface LineWords {
  what: string;

  /** Small under it, such as "54 g used by Drawer label". */
  under: string[];

  change: string;

  left: string;

  how: string;

  /** Sure by a scale: it gets the green check. */
  isMeasured: boolean;
}

const WASTE_MISSING = 'Colour-change waste probably not included';

export function lineWords(
  line: HistoryLine,
  holds: readonly HistoryHold[],
  lines: readonly HistoryLine[] = [],
): LineWords {
  const words = wordsOfKind(line, holds, lines);
  // The weighing said something else before the empty weight was changed.
  const before = line.previous_net_g === null ? [] : [`was ${exactGrams(line.previous_net_g)}`];
  const note = line.note ? [`“${line.note}”`] : [];

  return {
    change: changeText(line),
    left: leftText(line),
    isMeasured: words.how === 'Measured',
    ...words,
    under: [...words.under, ...before, ...note],
  };
}

type KindWords = Pick<LineWords, 'what' | 'under' | 'how'> &
  Partial<Pick<LineWords, 'change' | 'left'>>;

function wordsOfKind(
  line: HistoryLine,
  holds: readonly HistoryHold[],
  lines: readonly HistoryLine[],
): KindWords {
  const print = line.print_label ?? 'A print';

  switch (line.kind) {
    case 'first_amount':
      return line.gross_g === null
        ? { what: 'First amount, rough', under: [], how: 'Rough', change: 'Start' }
        : {
            what: `First weight, ${scale(line)}`,
            under: [],
            how: weighedHow(line),
            change: 'Start',
          };
    case 'weighed':
      return {
        what: `Weighed, ${scale(line)}`,
        under: line.used_g ? [`${exactGrams(line.used_g)} used by ${print}`] : [],
        how: weighedHow(line),
      };
    case 'rough_amount':
      return { what: 'Rough amount', under: [], how: 'Rough' };
    case 'number_was_wrong':
      return {
        what: `The number was wrong, set to ${exactGrams(line.left_g)}`,
        under: [],
        how: 'Rough',
      };
    case 'weighed_not_counted':
      return {
        what: line.gross_g === null ? typedText(line) : `Weighed, ${scale(line)}`,
        under: notCountedReason(line, holds, lines),
        how: line.not_counted === 'undone' ? 'Undone' : 'Not counted',
        change: 'No change',
      };
    case 'empty_weight_changed':
      return {
        what:
          line.previous_tare_g === null
            ? `Empty weight changed, ${exactGrams(line.tare_g)}`
            : `Empty weight changed, ${exactGrams(line.previous_tare_g)} to ${exactGrams(line.tare_g)}`,
        under: line.previous_tare_g === null ? ['Not entered before'] : [],
        how: line.not_counted === 'undone' ? 'Undone' : 'Entered by you',
        change: 'No change',
      };
    case 'threw_away':
      return { what: 'Threw away or cut off', under: [], how: 'Entered by you' };
    case 'added':
      return { what: 'Filament added', under: [], how: 'Entered by you' };
    case 'undone':
      return { what: undoneText(line), under: [], how: 'Undone' };
    case 'print':
      return {
        what: print,
        under: [
          ...(line.already_weighed ? ['Already in the weighing after it'] : []),
          ...(line.is_estimate && line.waste_missing ? [WASTE_MISSING] : []),
        ],
        how: line.is_estimate ? 'From the slicer' : 'Entered by you',
      };
    case 'print_open':
      return openPrint(line, holds, print);
    case 'print_corrected':
      return { what: print, under: [], how: 'Correction' };
    case 'print_moved':
      return { what: movedText(line, print), under: [], how: 'Correction' };
    case 'print_removed':
      return {
        what: `${print} removed from your prints`,
        under: removedReason(line),
        how: 'Correction',
      };
    case 'print_put_back':
      return { what: `${print} put back`, under: ['The print counts again'], how: 'Correction' };
    case 'print_taken_back':
      return { what: `${print}, taken back`, under: [], how: 'Correction' };
    case 'already_recorded':
      return {
        what: `${print} was reported again`,
        under: [],
        how: 'Already recorded',
        change: 'No change',
      };
  }
}

/** Grams that the owner typed instead of weighing. */
function typedText(line: HistoryLine): string {
  const kind = line.corrects_amount ? 'The number was wrong' : 'Rough amount';

  return `${kind}, ${exactGrams(line.stated_g)}`;
}

/** "392 g less 200 g empty"; only the weight while the empty weight isn't known. */
function scale(line: HistoryLine): string {
  if (line.gross_g === null || line.tare_g === null) {
    return exactGrams(line.gross_g);
  }

  return `${exactGrams(line.gross_g)} less ${exactGrams(line.tare_g)} empty`;
}

function weighedHow(line: HistoryLine): string {
  return line.tare_is_guess ? 'Rough' : 'Measured';
}

/**
 * The print that a weighing was unsure about. The weighing carries only its id; the name is on the
 * print's own hold or history line.
 */
export function unsurePrintName(
  attemptId: string | null,
  holds: readonly HistoryHold[],
  lines: readonly HistoryLine[],
): string {
  const hold = holds.find((one) => one.print_id === attemptId && one.label);
  const line = lines.find((one) => one.attempt_id === attemptId && one.print_label);

  return (attemptId && (hold?.label ?? line?.print_label)) || 'the print';
}

function notCountedReason(
  line: HistoryLine,
  holds: readonly HistoryHold[],
  lines: readonly HistoryLine[],
): string[] {
  switch (line.not_counted) {
    case 'order_unknown':
      if (!line.during_attempt_id) {
        return ['Timing uncertain. Stock unchanged.'];
      }
      return [
        `Not counted: you weren’t sure if ${unsurePrintName(line.during_attempt_id, holds, lines)} had started`,
      ];
    case 'empty_weight_unknown':
      return ['Not counted: the empty weight isn’t known'];
    default:
      return line.not_counted && line.not_counted !== 'undone'
        ? ['Below the empty weight. Stock unchanged.']
        : [];
  }
}

/**
 * The line that "Undo the change" stands under: a change of the empty weight that the server can
 * still undo, with nothing saved after it. Prints that wait stand on top and don't count. Newest first.
 */
export function undoableEmptyWeightLine(lines: readonly HistoryLine[]): string | null {
  const newest = lines.find((line) => line.kind !== 'print_open');
  return newest?.kind === 'empty_weight_changed' && newest.undo_event_id ? newest.id : null;
}

/** The line names what was taken back by the direction of its change. */
function undoneText(line: HistoryLine): string {
  const change = toThousandths(line.change_g) ?? 0n;

  if (change > 0n) {
    return 'Threw away or cut off, undone';
  }

  return change < 0n ? 'Filament added, undone' : 'Undone';
}

function openPrint(line: HistoryLine, holds: readonly HistoryHold[], print: string): KindWords {
  const hold = holds.find((one) => one.print_id === line.attempt_id);
  const isRunning = hold?.phase === 'running';
  const reserved = !isRunning && hold?.grams ? hold.grams : null;

  return {
    what: isRunning ? `${print}, printing now` : print,
    under: reserved ? [`Its ${exactGrams(reserved)} stays reserved until you confirm it`] : [],
    how: 'Not confirmed yet',
    change: 'Unknown',
    left: 'Unknown',
  };
}

function movedText(line: HistoryLine, print: string): string {
  const other = line.other_spool?.label;

  if (!other) {
    return `${print} moved`;
  }

  // Unknown grams can only be on the spool that the print moved to.
  const gaveBack = line.change_g !== null && (toThousandths(line.change_g) ?? 0n) >= 0n;

  return `${print} moved ${gaveBack ? 'to' : 'from'} ${other}`;
}

function removedReason(line: HistoryLine): string[] {
  if (!line.used_g) {
    return [];
  }

  const comesBack = (toThousandths(line.change_g) ?? 0n) > 0n;
  const grams = exactGrams(line.used_g);

  return [
    comesBack ? `Its ${grams} goes back on the spool` : `Its ${grams} was already in the weighing`,
  ];
}

/** "2.3 g less", "5 g more", "No change" or "Unknown". */
function changeText(line: HistoryLine): string {
  const change = toThousandths(line.change_g);

  if (change === null) {
    return 'Unknown';
  }

  if (change === 0n) {
    return 'No change';
  }

  const grams = exactGrams(line.change_g!.replace('-', ''));

  const prefix = line.is_estimate || line.tare_is_guess ? '≈' : '';
  return `${prefix}${grams} ${change < 0n ? 'less' : 'more'}`;
}

function leftText(line: HistoryLine): string {
  if (line.left_g === null) {
    return 'Unknown';
  }

  const left = exactGrams(line.left_g);

  if (left === 'Probably empty') {
    return left;
  }
  if (line.left_is_at_most) {
    return `At most ${left}`;
  }
  return line.is_estimate || line.tare_is_guess || line.kind === 'rough_amount' ? `≈${left}` : left;
}
