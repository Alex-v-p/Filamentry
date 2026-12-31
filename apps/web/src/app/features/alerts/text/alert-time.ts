import { calendarDate, formatTime } from '../../../core/format/instant';
import type { InboxRow } from '../data/alert-types';

type Timed = Pick<InboxRow, 'started_at' | 'is_today' | 'is_demo'>;

/** In a row of the normal view: the time today, else the day. A demo day has its year. */
export function rowTime(row: Timed): string {
  if (row.is_today) {
    return formatTime(row.started_at) ?? 'Unknown';
  }

  return calendarDate(row.started_at, Date.now(), { full: row.is_demo }) ?? 'Unknown';
}
