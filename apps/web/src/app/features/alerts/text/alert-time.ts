import {
  calendarDate,
  formatDateTime,
  formatTime,
  joinDayAndTime,
} from '../../../core/format/instant';
import type { InboxRow } from '../data/alert-types';

type Timed = Pick<InboxRow, 'started_at' | 'is_today' | 'is_demo'>;

/** In a row of the normal view: the time today, else the day. A demo day has its year. */
export function rowTime(row: Timed): string {
  if (row.is_today) {
    return formatTime(row.started_at) ?? 'Unknown';
  }

  return calendarDate(row.started_at, Date.now(), { full: row.is_demo }) ?? 'Unknown';
}

/** In the filtered list and in details: day and time. */
export function fullTime(value: string, fullDemoDate = false): string {
  if (fullDemoDate) {
    return (
      joinDayAndTime(calendarDate(value, Date.now(), { full: true }), formatTime(value)) ??
      'Unknown'
    );
  }

  return formatDateTime(value) ?? 'Unknown';
}
