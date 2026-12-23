import { LocalTime, timeOfMinutes } from './local-time';
import { Parsed, parsedProblem, parsedValue } from './parsed';

const DAY_MINUTES = 24 * 60;

const TIME = /^(\d{1,2})(?:\s*[:.]\s*(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?$/;
const DIGITS_ONLY = /^(\d{1,2})(\d{2})\s*(am|pm|a\.m\.|p\.m\.)?$/;

export interface TimeRules {
  /** 24:00, the midnight after the day, is only possible as an end. */
  isEnd?: boolean;
}

/** Accepts 1815, 18.15, 18:15 and 6:15 pm. */
export function parseTime(text: string, rules: TimeRules = {}): Parsed<LocalTime> {
  const trimmed = text.trim().toLowerCase();

  if (trimmed === '') {
    return parsedValue<LocalTime>(null);
  }

  const minutes = readMinutes(trimmed);
  const isPossible =
    minutes !== null && (minutes < DAY_MINUTES || (rules.isEnd && minutes === DAY_MINUTES));

  if (!isPossible) {
    const last = rules.isEnd ? '24:00' : '23:59';

    return parsedProblem(`${text.trim()} isn’t a time. Use 00:00 to ${last}.`);
  }

  return parsedValue(timeOfMinutes(minutes));
}

function readMinutes(text: string): number | null {
  const match = DIGITS_ONLY.exec(text) ?? TIME.exec(text);

  if (!match) {
    return null;
  }

  const [, hourText, minuteText, half] = match;

  // A lone "18" could still become 18:15; only "6 pm" is complete without minutes.
  if (minuteText === undefined && !half) {
    return null;
  }

  const hour = Number(hourText);
  const minute = Number(minuteText ?? 0);

  if (minute > 59) {
    return null;
  }

  if (!half) {
    return hour * 60 + minute;
  }

  if (hour < 1 || hour > 12) {
    return null;
  }

  const afternoon = half.startsWith('p') ? 12 : 0;

  return ((hour % 12) + afternoon) * 60 + minute;
}
