/** The lines of the undo window: each value as it is now and as it comes back. */
import { formatDuration } from '../../../core/format/duration';
import { formatGramsAmount } from '../../../shared/ui/numbers/amounts';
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
  spool_id: string;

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
    name: spoolName(entry, amount.spool_id || undefined),
    now: grams(amount.net_g_before),
    after: grams(amount.net_g_after),
  }));
}

export function previewRows(entry: Entry, preview: UndoPreview): PreviewRow[] {
  const amounts = spoolAmounts(entry, preview);
  const amountRows = amounts.map((amount) => ({
    label: amounts.length > 1 ? amount.name : 'Filament left',
    value: `${amount.now} to ${amount.after}`,
  }));

  // Settings, alerts and mutes write their own line about what comes back.
  const detail = preview.facts['detail'];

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
