/** Every sentence of the Compare page that depends on data. */

import { fromThousandths, toThousandths } from '../../../core/format/decimal';
import type { IconName } from '../../../shared/ui/icon/icons';
import type { StatusKind } from '../../../shared/ui/feedback';
import { formatGramsAmount, formatPrintTime } from '../../../shared/ui/numbers';
import { sideText } from '../../../shared/viewer/size-text';
import type {
  CompareAmount,
  CompareDifference,
  CompareRow,
  CompareRowKey,
  CompareSide,
  Comparison,
  FitStatus,
  PrintResult,
} from './compare-types';

export interface StatusWords {
  kind: StatusKind;
  icon: IconName;
  words: string;
}

const FIT: Record<FitStatus, StatusWords> = {
  fits: { kind: 'ok', icon: 'check', words: 'Fits' },
  poor_fit: { kind: 'warn', icon: 'warn', words: 'Poor fit' },
  print_failed: { kind: 'bad', icon: 'x', words: 'Print failed' },
  not_checked: { kind: 'none', icon: 'clock', words: 'Not checked' },
};

const RESULT: Record<PrintResult, StatusWords> = {
  printed_fits: { kind: 'ok', icon: 'check', words: 'Printed, fits' },
  printed_poor_fit: { kind: 'warn', icon: 'warn', words: 'Printed, poor fit' },
  good: { kind: 'ok', icon: 'check', words: 'Good' },
  print_failed: FIT.print_failed,
  not_checked: FIT.not_checked,
};

const ROW_TITLES: Record<CompareRowKey, string> = {
  height: 'Height',
  footprint: 'Footprint',
  note: 'Note',
  material: 'Material',
  used: 'Used',
  estimate: 'Estimate',
  print_time: 'Print time',
  result: 'Result',
};

const UNIT_WORDS = { mm: 'mm', cm: 'cm', inch: 'inches' } as const;

export function isTwoModels({ left, right }: Comparison): boolean {
  return left.modelId !== right.modelId;
}

export function titleOf(comparison: Comparison): string {
  const { left, right } = comparison;

  return isTwoModels(comparison)
    ? `Compare ${left.modelName} and ${right.modelName}`
    : `What changed from ${left.label} to ${right.label}`;
}

/** `"Revision b"`; with two models `"Cable sleeve, revision b"`. */
export function sideName(side: CompareSide, withModel: boolean): string {
  return withModel ? `${side.modelName}, revision ${side.label}` : `Revision ${side.label}`;
}

/** `"Fits, in use"` */
export function fitWords(side: CompareSide, withInUse = true): StatusWords {
  const fit = FIT[side.status];

  return side.isInUse && withInUse ? { ...fit, words: `${fit.words}, in use` } : fit;
}

export function resultWords(result: PrintResult): StatusWords {
  return RESULT[result];
}

/** A side with a file whose unit nobody knows: nothing of it can be given in mm. */
function hasUnknownUnit(side: CompareSide): boolean {
  return side.view !== null && side.factor === null;
}

/** `"Height, b assumed mm"`; `"Height, assumed mm"` when that is so for both. */
export function rowTitle(row: CompareRow, comparison: Comparison): string {
  const { left, right } = comparison;
  const assumed = [left, right].filter((side) => side.unitOrigin === 'assumed');

  if (row.key !== 'height' || !assumed.length) {
    return ROW_TITLES[row.key];
  }

  if (assumed.length === 2) {
    return 'Height, assumed mm';
  }

  const [side] = assumed;
  const name = isTwoModels(comparison) ? `${side.modelName} ${side.label}` : side.label;

  return `Height, ${name} assumed mm`;
}

/** Empty when that side has nothing to say; "Unknown" when it should have. */
export function amountText(amount: CompareAmount | null): string {
  if (!amount) {
    return '';
  }

  switch (amount.kind) {
    case 'unknown':
      return 'Unknown';
    case 'text':
      return amount.text;
    case 'length':
      return `${sideText(amount.mm)} mm`;
    case 'footprint':
      return `${sideText(amount.widthMm)} × ${sideText(amount.depthMm)} mm`;
    case 'grams':
      return formatGramsAmount(amount.grams, amount.isExact ? 'exact' : 'used') ?? 'Unknown';
    case 'seconds':
      return formatPrintTime(amount.seconds) ?? 'Unknown';
    case 'result':
      return RESULT[amount.result].words;
    case 'no_good_print':
      return 'No good print';
    case 'no_estimate':
      return 'No estimate';
  }
}

export function differenceText(difference: CompareDifference | null): string {
  if (!difference) {
    return '';
  }

  switch (difference.code) {
    case 'same':
      return 'Same';
    case 'different':
      return 'Different';
    case 'cannot_compare':
      return 'Can’t compare';
    case 'height':
      return sideDifference(difference.mm, 'taller', 'shorter') ?? 'Same';
    case 'footprint':
      return (
        [
          sideDifference(difference.widthMm, 'wider', 'narrower'),
          sideDifference(difference.depthMm, 'deeper', 'less deep'),
        ]
          .filter((text) => text !== null)
          .join(', ') || 'Same'
      );
    case 'grams':
      return gramsDifference(difference.grams, difference.isExact);
    case 'seconds':
      return secondsDifference(difference.seconds);
  }
}

/** A difference to read first; "Same" and "Can't compare" stay in the background. */
export function isRealDifference(difference: CompareDifference | null): boolean {
  return !['', 'Same', 'Can’t compare'].includes(differenceText(difference));
}

/** `null` when it is too small to show. */
function sideDifference(mm: number, more: string, less: string): string | null {
  const size = sideText(Math.abs(mm));

  return size === '0' ? null : `${size} mm ${mm > 0 ? more : less}`;
}

function gramsDifference(grams: string, isExact: boolean): string {
  const difference = toThousandths(grams);

  if (difference === null) {
    return 'Can’t compare';
  }

  if (difference === 0n) {
    return 'Same';
  }

  const size = fromThousandths(difference < 0n ? -difference : difference, 3);
  const text = formatGramsAmount(size, isExact ? 'exact' : 'used');

  return `${text} ${difference > 0n ? 'more' : 'less'}`;
}

function secondsDifference(seconds: number): string {
  return seconds === 0
    ? 'Same'
    : `${formatPrintTime(Math.abs(seconds))} ${seconds > 0 ? 'longer' : 'shorter'}`;
}

/** The rows both sides have nothing for are left out. */
export function shownRows(comparison: Comparison): readonly CompareRow[] {
  return comparison.rows
    .filter(({ left, right }) => left || right)
    .map((row) => withoutUnknownSizes(row, comparison));
}

/** Whatever came with the row, a size without a unit is never given or compared in mm. */
function withoutUnknownSizes(row: CompareRow, { left, right }: Comparison): CompareRow {
  const isSize = row.key === 'height' || row.key === 'footprint';

  if (!isSize || ![left, right].some(hasUnknownUnit)) {
    return row;
  }

  const amountOf = (side: CompareSide, amount: CompareAmount | null) =>
    amount && hasUnknownUnit(side) ? ({ kind: 'unknown' } as const) : amount;

  return {
    key: row.key,
    left: amountOf(left, row.left),
    right: amountOf(right, row.right),
    difference: { code: 'cannot_compare' },
  };
}

/** What the line under the two views says about their scale; `null` when nothing is to be said. */
export function scaleWords(comparison: Comparison, isOverlay: boolean): string | null {
  const unknown = [comparison.left, comparison.right].filter((side) => side.factor === null);

  if (!unknown.length) {
    return isOverlay
      ? 'Both stand on the same corner, at the same scale.'
      : 'Both views turn together. Shown at the same scale.';
  }

  // With both unknown there is no one side to name, and D2 has no words for it.
  if (unknown.length === 2) {
    return null;
  }

  const [side] = unknown;
  const name = isTwoModels(comparison) ? sideName(side, true) : `revision ${side.label}`;

  return `Both views turn together. Not at the same scale, the size of ${name} is unknown.`;
}

export interface CompareMessage {
  kind: 'info' | 'warn';
  heading: string;
  text: string;
  /** The side whose unit is only assumed. */
  setUnitOf?: CompareSide;
}

export function messagesOf(comparison: Comparison): CompareMessage[] {
  const messages: CompareMessage[] = [];

  if (comparison.sameness === 'same_file') {
    messages.push({
      kind: 'info',
      heading: 'These two have the same file',
      text: 'Only your notes and results differ.',
    });
  }

  if (comparison.sameness === 'same_shape') {
    messages.push({
      kind: 'info',
      heading: 'Same shape',
      text: 'Only the slicer settings differ.',
    });
  }

  return [...messages, ...unitMessage(comparison)];
}

function unitMessage(comparison: Comparison): CompareMessage[] {
  const { left, right } = comparison;
  const chosen = [left, right].find((side) => side.unitOrigin === 'owner' && side.unit);
  const assumed = [left, right].find((side) => side.unitOrigin === 'assumed');

  if (!chosen?.unit || !assumed) {
    return [];
  }

  const withModel = isTwoModels(comparison);

  return [
    {
      kind: 'warn',
      heading: 'Sizes may not match',
      text:
        `${sideName(chosen, withModel)} is in ${UNIT_WORDS[chosen.unit]}, set by you. ` +
        `${sideName(assumed, withModel)} is assumed to be mm.`,
      setUnitOf: assumed,
    },
  ];
}

/** `", 12 mm high"`, or nothing when the height isn't known. */
function heightOf(comparison: Comparison, side: 'left' | 'right'): string {
  const height = shownRows(comparison).find((row) => row.key === 'height')?.[side];

  return height?.kind === 'length' ? `, ${amountText(height)} high` : '';
}

/** Says which model of the overlay is which. `standsOut` is the place of the slider. */
export function overlayWords(comparison: Comparison, standsOut: number): string {
  const { left, right } = comparison;
  const withModel = isTwoModels(comparison);
  const name = (side: CompareSide) => (withModel ? sideName(side, true) : side.label);
  const first = `${name(left)}${heightOf(comparison, 'left')}`;
  const second = `${name(right)}${heightOf(comparison, 'right')}`;

  if (standsOut === 50) {
    return `Solid: ${first}, and ${second}.`;
  }

  return standsOut > 50
    ? `See-through: ${first}. Solid: ${second}.`
    : `Solid: ${first}. See-through: ${second}.`;
}

/** `"Solid is b, 12 mm high. See-through is a, 18 mm high."`: a phone has no slider (board M26). */
export function phoneOverlayWords(comparison: Comparison): string {
  const { left, right } = comparison;
  const withModel = isTwoModels(comparison);
  const name = (side: CompareSide) => (withModel ? sideName(side, true) : side.label);

  return (
    `Solid is ${name(right)}${heightOf(comparison, 'right')}. ` +
    `See-through is ${name(left)}${heightOf(comparison, 'left')}.`
  );
}

/** `"Compare a and b"`, for the bar on a phone. */
export function phoneTitle({ left, right }: Comparison): string {
  return `Compare ${left.label} and ${right.label}`;
}

/** The dark button names the revision on the right (board M24.10). Two models have none. */
export function mainButton(
  comparison: Comparison,
): { action: 'print' | 'use'; label: string } | null {
  const { right } = comparison;

  if (isTwoModels(comparison)) {
    return null;
  }

  return right.isInUse
    ? { action: 'print', label: `Print revision ${right.label}` }
    : { action: 'use', label: `Use revision ${right.label}` };
}

/** Board M20 comes first after a poor fit or a failed print. */
export function asksBeforeUse(side: CompareSide): boolean {
  return side.status === 'poor_fit' || side.status === 'print_failed';
}
