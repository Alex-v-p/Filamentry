/**
 * Which spools a picker offers, how they are found and what stands under a name (D4, "Weigh" and
 * H15.4 to H15.6). The order is that of the Filament list.
 */
import { formatGramsAmount } from '../../../shared/ui/numbers/amounts';
import { formatWhen, weightAge } from '../../../shared/ui/numbers/times';
import type { components } from '../../../core/api/generated/api';
import { onSpoolText } from '../text/amount-text';

export type SpoolRow = components['schemas']['SpoolRow'];

/** Which spools are offered: those of a print that is the owner's own, of a demo print, or all. */
export type OfferedSpools = 'own' | 'demo' | 'both';

export function offeredRows(rows: readonly SpoolRow[], offers: OfferedSpools): SpoolRow[] {
  if (offers !== 'both') {
    const isDemo = offers === 'demo';

    return rows.filter((row) => row.spool.is_demo === isDemo);
  }

  // Both kinds: the owner's own first, otherwise as the list has them.
  return [...rows].sort(
    (first, second) => Number(first.spool.is_demo) - Number(second.spool.is_demo),
  );
}

/** "b05" finds B-05, and words can come in any order. */
export function findRows(rows: readonly SpoolRow[], typed: string): SpoolRow[] {
  const words = typed.toLowerCase().split(/\s+/).filter(Boolean);

  return rows.filter((row) => {
    const { label, code, material, colour_name } = row.spool;
    const haystack = [label, code, code?.replace('-', ''), material, colour_name, row.brand]
      .join(' ')
      .toLowerCase();

    return words.every((word) => haystack.includes(word));
  });
}

/**
 * "PETG, 158 g left, 2 days ago". With `fullDates`, for a sample spool while another printer source
 * is set, the date stands in place of the age (D9, "Which clock").
 */
export function weighDetail(row: SpoolRow, nowMs: number, fullDates: boolean): string {
  const material = row.spool.material ?? 'Material unknown';
  const weighed = row.last_weighing;

  if (!weighed) {
    return `${material}, never weighed`;
  }

  if (row.amount.certainty === 'rough' && row.amount.net_g !== null) {
    const grams = formatGramsAmount(row.amount.net_g)!;

    return `${material}, about ${grams} left, rough`;
  }

  const age = fullDates
    ? formatWhen(weighed.measured_at, nowMs, { fullDate: true })?.text
    : weightAge(weighed.measured_at, nowMs)?.text;

  return `${material}, ${amountLeft(row)}${age ? `, ${age}` : ''}`;
}

/** For choosing what is in a slot: "PETG, 176 g left, on the shelf". */
export function slotDetail(row: SpoolRow, inField: boolean): string {
  if (!inField && row.slot) {
    return row.slot.channel === null
      ? 'Already on the spool holder'
      : `Already in slot ${row.slot.channel}`;
  }

  const base = `${row.spool.material ?? 'Material unknown'}, ${amountLeft(row)}`;

  if (!inField) {
    return base;
  }

  if (row.is_before_running_print) {
    return `${base} before the print running now`;
  }

  return row.slot ? base : `${base}, on the shelf`;
}

function amountLeft(row: SpoolRow): string {
  const text = onSpoolText(row.amount);

  return row.amount.net_g === null ? text : `${text} left`;
}
