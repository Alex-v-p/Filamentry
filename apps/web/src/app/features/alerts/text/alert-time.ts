import { formatDate, formatDateTime, formatTime } from '../../../core/format/instant';
import type { InboxRow } from '../data/alert-types';

type Timed = Pick<InboxRow, 'started_at' | 'is_today' | 'is_demo'>;

/** In a row of the normal view: the time today, else the day. A demo day has its year. */
export function rowTime(row: Timed): string {
  if (row.is_today) {
    return formatTime(row.started_at) ?? '';
  }

  const day = formatDate(row.started_at) ?? '';

  return row.is_demo ? day : day.replace(/ \d{4}$/, '');
}

/** In the filtered list and in details: day and time. */
export function fullTime(value: string): string {
  return formatDateTime(value) ?? '';
}
