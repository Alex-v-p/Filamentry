import type { components } from '../../../core/api/generated/api';
import { formatDuration } from '../../../core/format/duration';
import { formatGrams } from '../../../core/format/grams';

type EditPlate = components['schemas']['EditPlateView'];
type EditTotals = components['schemas']['EditTotals'];
type Status = components['schemas']['RowStatus'];

/** `"03 Front hood"`; never empty. */
export function plateName(plate: { number: string | null; name: string | null }): string {
  return [plate.number, plate.name].filter(Boolean).join(' ') || 'Unnamed plate';
}

/** Why a plate has no figures that can be planned; null when all of them are current. */
export function estimateProblem(plate: EditPlate): string | null {
  const states = plate.lines.map((line) => line.estimate_state);
  const hasUnknown =
    plate.duration_s === null ||
    plate.lines.length === 0 ||
    plate.lines.some((line) => line.grams === null);

  if (states.includes('old')) {
    return 'Old estimate, slice again';
  }

  if (states.some((state) => state !== null && state !== 'current')) {
    return 'Shape not checked, confirm it';
  }

  return hasUnknown ? 'No estimate' : null;
}

/** `"149.82 g, 6 h 12 min, without plate 2"`. An unknown total is never 0. */
export function totalsText(totals: EditTotals): string {
  const prints = totals.plates === 1 ? '1 print' : `${totals.plates} prints`;
  const grams = totals.grams === null ? 'Unknown' : `≈${formatGrams(totals.grams)}`;
  const time = totals.duration_s === null ? 'Unknown' : `≈${formatDuration(totals.duration_s)}`;
  const without = totals.without.length;
  const left =
    without === 0
      ? ''
      : without === 1
        ? `, without plate ${totals.without[0].number ?? totals.without[0].name ?? ''}`.trimEnd()
        : `, without ${without} plates`;

  return `${prints}, ${grams}, ${time}${left}`;
}

const DONE_WORDS: Partial<Record<Status, string>> = {
  failed: 'Failed',
  partly_good: 'Partly good',
  cancelled: 'Cancelled',
  to_confirm: 'Confirm print',
  printing: 'Printing',
  finished: 'Finished',
};

/** The status of a plate that already started, as plain text (boards K59 and K60). */
export function startedText(status: Status | null): string {
  return (status && DONE_WORDS[status]) ?? 'Started';
}
