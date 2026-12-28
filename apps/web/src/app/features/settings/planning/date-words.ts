/* How dates away and at home are written on the settings page (docs/design/D9.md, F15, F17). */
import type { components } from '../../../core/api/generated/api';
import { calendarDate } from '../../../core/format/instant';
import { MONTHS } from '../../../shared/ui/forms/values/date-text';
import type { LocalDay } from '../../../shared/ui/forms/values/local-time';

export type DatesView = components['schemas']['DatesView'];

function dayOfMonth(day: LocalDay): string {
  return `${Number(day.slice(8))} ${MONTHS[Number(day.slice(5, 7)) - 1]}`;
}

/** "24 and 25 January", "30 January", "30 January to 1 February". */
export function shortRange(first: LocalDay, last: LocalDay): string {
  if (first === last) {
    return dayOfMonth(first);
  }

  const isOneMonth = first.slice(0, 7) === last.slice(0, 7);
  const isNextDay = Date.parse(last) - Date.parse(first) === 86_400_000;

  if (isOneMonth) {
    return `${Number(first.slice(8))} ${isNextDay ? 'and' : 'to'} ${dayOfMonth(last)}`;
  }

  return `${dayOfMonth(first)} to ${dayOfMonth(last)}`;
}

/** The first line of a row. */
export function rowTitle(dates: DatesView, today: LocalDay): string {
  const { kind, first_day: first, last_day: last, from_time: from, until_time: until } = dates;
  const nowMs = Date.parse(`${today}T12:00:00Z`);
  const longDay = (day: LocalDay) =>
    calendarDate(`${day}T12:00:00Z`, nowMs, { full: dates.is_demo }) ?? 'Unknown date';

  if (first === last) {
    return `${longDay(first)}, ${from} to ${until}`;
  }

  if (kind === 'away') {
    return `${longDay(first)}, ${from} to ${longDay(last)}, ${until}`;
  }

  return `${longDay(first)} to ${longDay(last)}, ${from} to ${until} each day`;
}

/** The second line of a row. */
export function rowText(dates: DatesView): string {
  if (dates.kind === 'away') {
    return 'Away. No swaps in this time. Your weekly hours come back by themselves.';
  }

  const days = dates.first_day === dates.last_day ? 'that day' : 'on those days';

  return `Home. These hours replace your usual ones ${days}.`;
}
