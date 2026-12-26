/* How dates away and at home are written on the settings page (docs/design/D9.md, F15, F17). */
import { MONTHS, WEEKDAYS } from '../../../shared/ui/forms/values/date-text';
import { LocalDay, weekday } from '../../../shared/ui/forms/values/local-time';
import type { components } from '../../../core/api/generated/api';

export type DatesView = components['schemas']['DatesView'];

function dayOfMonth(day: LocalDay): string {
  return `${Number(day.slice(8))} ${MONTHS[Number(day.slice(5, 7)) - 1]}`;
}

/** "Sat 24 January", with the year when `withYear`. */
function longDay(day: LocalDay, withYear: boolean): string {
  const year = withYear ? ` ${day.slice(0, 4)}` : '';

  return `${WEEKDAYS[weekday(day)]} ${dayOfMonth(day)}${year}`;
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
  const withYear =
    dates.is_demo || [first, last].some((day) => day.slice(0, 4) !== today.slice(0, 4));

  if (first === last) {
    return `${longDay(first, withYear)}, ${from} to ${until}`;
  }

  if (kind === 'away') {
    return `${longDay(first, withYear)}, ${from} to ${longDay(last, withYear)}, ${until}`;
  }

  return `${longDay(first, withYear)} to ${longDay(last, withYear)}, ${from} to ${until} each day`;
}

/** The second line of a row. */
export function rowText(dates: DatesView): string {
  if (dates.kind === 'away') {
    return 'Away. No swaps in this time. Your weekly hours come back by themselves.';
  }

  const days = dates.first_day === dates.last_day ? 'that day' : 'on those days';

  return `Home. These hours replace your usual ones ${days}.`;
}
