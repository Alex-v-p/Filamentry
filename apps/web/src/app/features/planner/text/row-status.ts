/**
 * The status of a plate row (docs/design/D5.md, "Row status", board K61). The server names it; the
 * entries stand in the order in which the first that applies wins.
 */
import type { StatusKind } from '../../../shared/ui/feedback';
import type { IconName } from '../../../shared/ui/icon/icons';

export type RowStatus =
  | { code: 'failed' }
  | { code: 'partly_good'; good: number; of: number }
  | { code: 'cancelled' }
  | { code: 'to_confirm' }
  | { code: 'printing'; percent: number | null; name?: string | null }
  | { code: 'finished' }
  | { code: 'left_out_by_you' }
  | { code: 'no_estimate' }
  | { code: 'waiting_for_slice' }
  | { code: 'needs_slice' }
  | { code: 'old_estimate' }
  | { code: 'not_confirmed' }
  | { code: 'waits_for_weight'; spool: string }
  | { code: 'spool_in_use'; spool: string }
  | { code: 'no_spool'; colour: string }
  | { code: 'misses_deadline' }
  | { code: 'short'; spool: string; grams: number | null; atLeast: boolean }
  | { code: 'plate_not_planned'; plate: string }
  | { code: 'waits_for_fit'; plates: string[] }
  | { code: 'not_found' }
  | { code: 'planned' };

export interface RowStatusView {
  words: string;
  kind: StatusKind;
  icon: IconName;
}

type Table = {
  [Code in RowStatus['code']]: (status: Extract<RowStatus, { code: Code }>) => RowStatusView;
};

const view = (words: string, kind: StatusKind, icon: IconName): RowStatusView => ({
  words,
  kind,
  icon,
});

const TABLE: Table = {
  failed: () => view('Failed', 'bad', 'x'),
  partly_good: ({ good, of }) => view(`Partly good, ${good} of ${of}`, 'warn', 'warn'),
  cancelled: () => view('Cancelled', 'none', 'x'),
  to_confirm: () => view('Confirm print', 'warn', 'scale'),
  // Without a percentage there is none: never 0 %.
  printing: ({ percent, name }) => {
    const state = percent === null ? 'Printing' : `Printing, ${percent} %`;

    return view(name ? `${state}: ${name}` : state, 'none', 'printer');
  },
  finished: () => view('Finished', 'ok', 'check'),
  left_out_by_you: () => view('Left out by you', 'none', 'minus'),
  no_estimate: () => view('No estimate', 'warn', 'warn'),
  waiting_for_slice: () => view('Waiting for a new slice', 'warn', 'clock'),
  needs_slice: () => view('Needs a new slice', 'warn', 'warn'),
  old_estimate: () => view('Old estimate, slice again', 'warn', 'warn'),
  not_confirmed: () => view('Shape not checked, confirm it', 'warn', 'warn'),
  waits_for_weight: ({ spool }) => view(`${spool} waits for a weight`, 'warn', 'scale'),
  spool_in_use: ({ spool }) => view(`${spool} is in use`, 'warn', 'spool'),
  no_spool: ({ colour }) => view(`No ${colour.toLowerCase()} spool`, 'warn', 'warn'),
  misses_deadline: () => view('Doesn’t fit before the deadline', 'warn', 'clock'),
  short: ({ spool, grams, atLeast }) => {
    if (grams === null) {
      return view(`Too little filament on ${spool}`, 'bad', 'warn');
    }

    return view(
      atLeast ? `At least ${grams} g short on ${spool}` : `${spool} is ${grams} g short`,
      'bad',
      'warn',
    );
  },
  plate_not_planned: ({ plate }) => view(`${plate} isn’t planned`, 'warn', 'warn'),
  waits_for_fit: ({ plates }) =>
    view(
      `Waits for the fit check of ${plates.length === 1 ? 'plate' : 'plates'} ${plates.join(' and ')}`,
      'none',
      'ruler',
    ),
  not_found: () => view('Still looking for a place', 'warn', 'clock'),
  planned: () => view('Planned', 'none', 'clock'),
};

export function rowStatusView(status: RowStatus): RowStatusView {
  const entry = TABLE[status.code] as (status: RowStatus) => RowStatusView;

  return entry(status);
}
