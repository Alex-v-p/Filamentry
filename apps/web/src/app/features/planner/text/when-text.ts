/** Days and times on the owner's clock, as the planner says them. */
import { formatTime, localDay } from '../../../core/format/instant';
import { daysBetween, weekday } from '../../../shared/ui/forms/values/local-time';

const SHORT_DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

const LONG_DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

export function shortDay(day: string): string {
  return SHORT_DAYS[weekday(day)];
}

/** `"15 Jan"` */
export function dayMonth(day: string): string {
  const [, month, date] = day.split('-').map(Number);

  return `${date} ${MONTHS[month - 1]}`;
}

/** `"19:01"` today, `"Fri 07:00"` later, `"Thu 07:15, 22 Jan"` from the eighth day. */
export function whenText(at: string | null, now: string): string {
  const day = localDay(at);
  const today = localDay(now);
  const time = formatTime(at);

  if (day === null || today === null || time === null) {
    return 'Unknown';
  }

  if (day === today) {
    return time;
  }

  const short = `${shortDay(day)} ${time}`;

  return daysBetween(today, day) >= 7 ? `${short}, ${dayMonth(day)}` : short;
}

/** `"Monday at 09:49"`, for a sentence. */
export function longWhen(at: string | null, now: string): string {
  const day = localDay(at);
  const today = localDay(now);
  const time = formatTime(at);

  if (day === null || today === null || time === null) {
    return 'at an unknown time';
  }

  if (day === today) {
    return `today at ${time}`;
  }

  const days = daysBetween(today, day);
  // A weekday alone means the coming one, so a past day needs its date.
  const date = days >= 7 || days < 0 ? `, ${dayMonth(day)}` : '';

  return `${LONG_DAYS[weekday(day)]} at ${time}${date}`;
}
