/**
 * New rows wait behind "1 new alert" unless the page is at the top and nothing is selected or
 * open (D7, "Refresh"). Rows that are on screen are updated in place.
 */
import type { InboxPage } from '../data/alert-types';

export interface Shown {
  /** The filters the page answers. Another list is shown at once. */
  key: string;

  page: InboxPage;

  /** How many new alerts are waiting. */
  waiting: number;
}

export function holdNewRows(
  previous: Shown | undefined,
  key: string,
  page: InboxPage,
  isBusy: boolean,
): Shown {
  if (!previous || previous.key !== key || !isBusy) {
    return { key, page, waiting: 0 };
  }

  const known = new Set(previous.page.items.map((row) => row.id));
  const items = page.items.filter((row) => known.has(row.id));

  const waiting = page.items.length - items.length;
  // Mark all covers the displayed snapshot, including its other pages.
  const asOf = waiting > 0 ? previous.page.as_of : page.as_of;

  return { key, page: { ...page, items, as_of: asOf }, waiting };
}
