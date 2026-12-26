import { shownMinutes } from '../../../../core/format/duration';
import { Parsed, parsedProblem, parsedValue } from './parsed';

/** Hours and minutes as typed. Both empty is Unknown. */
export interface DurationText {
  hours: string;
  minutes: string;
}

const MAX_HOURS = 999;
const SECONDS_PER_MINUTE = 60;

/** Whole seconds. One empty part counts as 0; more than 59 minutes are carried into the hours. */
export function parseDuration(text: DurationText): Parsed<number> {
  const hoursText = withoutUnit(text.hours, 'h');
  const minutesText = withoutUnit(text.minutes, 'min');

  if (hoursText === '' && minutesText === '') {
    return parsedValue<number>(null);
  }

  const isWhole = [hoursText, minutesText].every((part) => /^\d{0,6}$/.test(part));

  if (!isWhole) {
    return parsedProblem('Use whole hours and minutes.');
  }

  const totalMinutes = Number(hoursText) * 60 + Number(minutesText);

  if (totalMinutes === 0) {
    return parsedProblem('Leave it empty if you don’t know.');
  }

  if (totalMinutes >= (MAX_HOURS + 1) * 60) {
    return parsedProblem('Use 0 to 999 hours.');
  }

  return parsedValue(totalMinutes * SECONDS_PER_MINUTE);
}

export function durationText(seconds: number | null): DurationText {
  if (seconds === null) {
    return { hours: '', minutes: '' };
  }

  // The same rounding as every duration that is shown.
  const totalMinutes = shownMinutes(seconds);

  return { hours: String(Math.floor(totalMinutes / 60)), minutes: String(totalMinutes % 60) };
}

function withoutUnit(text: string, unit: string): string {
  const trimmed = text.trim().toLowerCase();

  return trimmed.endsWith(unit) ? trimmed.slice(0, -unit.length).trim() : trimmed;
}
