/** The words of "What can I start now?" (D5, "Start now, nights, calendar"). */
import type { components } from '../../../core/api/generated/api';
import { formatDuration } from '../../../core/format/duration';
import { gramsWords } from '../rules/plan-words';
import { spoolInUseText } from '../text/spool-in-use';

export type StartRow = components['schemas']['CanStartView'];

export type CannotRow = components['schemas']['CannotStartView'];

type AnyRow = StartRow | CannotRow;

type When = (value: string | null) => string;

export function rowName(row: AnyRow): string {
  const name = row.name ?? 'Unknown plate';

  return row.number === null ? name : `${row.number} ${name}`;
}

export function rowDetail(row: AnyRow): string {
  const spools = row.spools.map((spool) => spool.label).join(' and ');

  return [row.project_name, spools && `on ${spools}`].filter(Boolean).join(', ');
}

/** What a plate may not be called without (D5, "Sliced files"). Nothing "fits" plainly. */
export function rowMarks(row: AnyRow, isFitting: boolean): string[] {
  const marks: string[] = [];

  if (isFitting && row.waste_missing) {
    marks.push('Fits without colour-change waste');
  }

  if (row.shape_not_checked) {
    marks.push('Shape not checked');
  }

  return marks;
}

/** The first words stand out. */
export function effectWords(row: StartRow, when: When): { lead: string; rest: string } | null {
  const ends = row.plan_ends_now_at;

  switch (row.effect) {
    case 'next_in_plan':
      return {
        lead: 'Next in your plan.',
        rest: ends === null ? '' : `The last print still ends ${when(ends)}.`,
      };
    case 'no_effect':
      return { lead: 'No effect on your plan.', rest: '' };
    case 'delays_plan':
      if (row.delays_plan_s === null) {
        return { lead: 'How much this delays your plan is unknown.', rest: '' };
      }

      return {
        lead: `Delays your plan by ${formatDuration(row.delays_plan_s)}.`,
        rest: `The last print would end ${when(ends)} instead of ${when(row.plan_ends_before_at)}.`,
      };
    case 'no_plan':
      return null;
  }
}

export function reasonWords(row: CannotRow, when: When): string {
  const spool = row.spool?.label ?? 'the spool';

  switch (row.reason) {
    case 'spool_not_loaded':
      return `Needs ${spool}, which isn’t loaded.`;
    case 'spool_in_use':
      return `${spool}: ${spoolInUseText('in_use', row.in_use_by)}`;
    case 'no_estimate':
      return 'Unknown print time. Add a sliced file to know.';
    case 'old_estimate':
      return 'Old estimate. Slice it again.';
    case 'not_confirmed':
      return 'Shape not checked. Confirm the estimate.';
    case 'waits_for_fit':
      return row.ends_at === null
        ? 'Waits for a fit check.'
        : `Would end ${when(row.ends_at)}, but waits for a fit check.`;
    case 'too_little_filament':
      return row.short_g === null
        ? `Too little filament on ${spool}.`
        : `${gramsWords(row.short_g)} short on ${spool}.`;
    case 'too_long':
      return `Ends ${when(row.ends_at)}, too late. It may wait on the bed.`;
  }
}
