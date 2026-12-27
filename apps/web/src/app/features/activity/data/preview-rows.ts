/** The lines of the undo window: each value as it is now and as it comes back. */
import type { components } from '../../../core/api/generated/api';
import { formatDuration } from '../../../core/format/duration';
import { formatGramsAmount } from '../../../shared/ui/numbers/amounts';
import { roundedGrams } from '../../filament/text/amount-text';
import type { Entry, UndoPreview } from './activity-types';
import { FIELD_NAMES } from './entry-words';

export interface PreviewRow {
  label: string;

  value: string;
}

export interface SpoolAmount {
  name: string;

  now: string;

  after: string;
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

interface Amount {
  spool_id?: string;

  spool?: { id: string; label: string };

  /** What the accepted plan still wants of the spool. Null or missing: nothing. */
  plan?: components['schemas']['SpoolPlanOut'] | null;

  net_g_before: string | null;

  net_g_after: string | null;
}

/** "White W-02", as the entry calls it. */
export function spoolName(entry: Entry, spoolId?: string): string {
  const item = entry.items.find((one) => one.kind === 'spool' && (!spoolId || one.id === spoolId));

  return [item?.name, item?.code].filter(Boolean).join(' ');
}

/** The amounts of the spools that the undo changes, from the facts or from the one change. */
export function spoolAmounts(entry: Entry, preview: UndoPreview): SpoolAmount[] {
  const given = preview.facts['amounts'] as Amount[] | undefined;
  const change = preview.changes['net_g'] as { from: string | null; to: string | null } | undefined;
  const amounts =
    given ?? (change ? [{ spool_id: '', net_g_before: change.from, net_g_after: change.to }] : []);

  return amounts.map((amount) => ({
    name: spoolName(entry, amount.spool?.id ?? (amount.spool_id || undefined)),
    now: grams(amount.net_g_before),
    after: grams(amount.net_g_after),
  }));
}

export function previewRows(entry: Entry, preview: UndoPreview): PreviewRow[] {
  const amounts = spoolAmounts(entry, preview);
  const amountRows = [
    ...amounts.map((amount) => ({
      label: amounts.length > 1 ? amount.name : 'Filament left',
      value: `${amount.now} to ${amount.after}`,
    })),
    ...planRows(preview),
  ];

  // Settings, alerts and mutes write their own line about what comes back.
  const detail = preview.facts['detail'];

  const reserved = preview.changes['reserved_g'] as
    { from: string | null; to: string | null } | undefined;

  // Undoing an accepted plan: the total before and after (F12.27).
  if (entry.action.startsWith('plan.') && reserved) {
    const rows = [{ label: 'Reserved', value: `${grams(reserved.from)} to ${grams(reserved.to)}` }];
    const gone = 'No plan is accepted then. The sample plan was removed.';

    if (typeof detail === 'string' && detail.startsWith(gone)) {
      rows.push({ label: '', value: gone });
    }

    return rows;
  }

  if (typeof detail === 'string') {
    return [...amountRows, { label: '', value: detail }];
  }

  const changeRows = Object.entries(preview.changes).flatMap(([field, change]) => {
    const { from, to, unit } = change as { from: unknown; to: unknown; unit?: string };
    const now = valueText(from, unit);
    const after = valueText(to, unit);

    if (field === 'net_g' || now === null || after === null) {
      return [];
    }

    return [{ label: FIELD_NAMES[field] ?? '', value: `${now} back to ${after}` }];
  });

  return [...amountRows, ...changeRows];
}

/** "Your plan" for each spool that the accepted plan wants something of (F12.1, F12.18, F41.5). */
function planRows(preview: UndoPreview): PreviewRow[] {
  const amounts = (preview.facts['amounts'] as Amount[] | undefined) ?? [];

  return amounts.flatMap((amount) =>
    amount.plan ? [{ label: 'Your plan', value: planText(amount, amount.plan) }] : [],
  );
}

function planText(amount: Amount, plan: NonNullable<Amount['plan']>): string {
  const name = amount.spool?.label ?? 'The spool';

  if (plan.short_g !== null && Number(plan.short_g) > 0) {
    const atLeast = plan.at_least ? 'at least ' : '';

    return `${name} is then ${atLeast}${roundedGrams(plan.short_g, 'short')}`;
  }

  // Null: the server can't say that it fits.
  if (plan.still_fits !== true) {
    return `Unknown for ${name}`;
  }

  const fits = plan.waste_missing ? 'Still fits, without colour-change waste' : 'Still fits';

  // No grams to spare: `needs_g` leaves out started plates and prints outside the plan.
  if (!plan.used_by) {
    return fits;
  }

  const print = plan.used_by.name ?? 'A print';

  return `${fits}, but ${print} is using ${name}. Weigh it after the print.`;
}

function grams(value: string | null): string {
  return formatGramsAmount(value) ?? 'Unknown';
}

/** Null for a value that means nothing to the owner, such as an ID or a nested record. */
export function valueText(value: unknown, unit: string | undefined): string | null {
  if (value === null || value === undefined) {
    return 'Unknown';
  }

  if (unit === 'g') {
    return grams(String(value));
  }

  if (unit === 's') {
    return formatDuration(Number(value)) ?? 'Unknown';
  }

  if (typeof value === 'boolean') {
    return value ? 'on' : 'off';
  }

  if (Array.isArray(value)) {
    const texts = value.filter((one) => typeof one === 'string' && !UUID.test(one));

    if (texts.length !== value.length) {
      return null;
    }

    return texts.join(', ') || 'none';
  }

  if (typeof value === 'object' || UUID.test(String(value))) {
    return null;
  }

  return unit ? `${value} ${unit}` : String(value) || 'none';
}
