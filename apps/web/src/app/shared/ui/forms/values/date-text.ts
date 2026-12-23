import { LocalDay, addDays, daysBetween, toLocalDay, weekday } from './local-time';
import { Parsed, parsedProblem, parsedValue } from './parsed';

export const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

export const MONTHS = [
  'January',
  'February',
  'March',
  'April',
  'May',
  'June',
  'July',
  'August',
  'September',
  'October',
  'November',
  'December',
];

export interface DateRules {
  today: LocalDay;
  /** First and last day that can be chosen. */
  earliest?: LocalDay | null;
  latest?: LocalDay | null;
}

export interface DayRange {
  from: LocalDay;
  to: LocalDay;
}

const WEEKDAY_PREFIX = /^(mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?,?\s+/;
const ISO_DAY = /^(\d{4})-(\d{1,2})-(\d{1,2})$/;
const NUMBERS = /^(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{4}|\d{2}))?$/;
const NAMED_MONTH = /^(\d{1,2})\s*([a-z]{3,9})\.?,?(?:\s+(\d{4}))?$/;

// 29 February may be this far away, because 2100 is not a leap year.
const YEARS_AROUND = 8;

/** Accepts 19/1, 19-1-2026, "19 jan", "Mon 19 Jan 2026" and "tomorrow". */
export function parseDay(text: string, rules: DateRules): Parsed<LocalDay> {
  const trimmed = text.trim().toLowerCase();

  if (trimmed === '') {
    return parsedValue<LocalDay>(null);
  }

  return parsedDay(readDay(trimmed, rules), text.trim());
}

function parsedDay(day: LocalDay | null, text: string): Parsed<LocalDay> {
  return day === null
    ? parsedProblem(`${text} isn’t a date. Use a day and a month, like 19 Jan.`)
    : parsedValue(day);
}

export function isAllowedDay(day: LocalDay, rules: DateRules): boolean {
  // Days written as YYYY-MM-DD sort like dates.
  return !(rules.earliest && day < rules.earliest) && !(rules.latest && day > rules.latest);
}

/** Why a day can't be chosen, and what to do. */
export function dayProblem(day: LocalDay, rules: DateRules): string | null {
  const { today, earliest, latest } = rules;

  if (earliest && day < earliest) {
    const advice = `Choose ${dayOrToday(earliest, today)} or later.`;

    if (day >= today) {
      return advice;
    }

    const isYesterday = day === addDays(today, -1);

    return `${isYesterday ? 'That’s yesterday.' : 'That’s in the past.'} ${advice}`;
  }

  if (latest && day > latest) {
    const advice = `Choose ${dayOrToday(latest, today)} or earlier.`;

    return day > today ? `That’s after today. ${advice}` : advice;
  }

  return null;
}

/** "Mon 19 Jan 2026", or without the year where the space is short and the year is this one. */
export function dayText(day: LocalDay | null, omitYearOf?: LocalDay): string {
  if (day === null) {
    return '';
  }

  const year = day.slice(0, 4);
  const text = `${WEEKDAYS[weekday(day)]} ${shortDay(day)}`;

  return omitYearOf?.startsWith(year) ? text : `${text} ${year}`;
}

/**
 * For a narrow field that is typed in (P6.4): without the year only where reading the text again
 * gives the same day.
 */
export function shortDayText(day: LocalDay | null, rules: DateRules): string {
  const text = dayText(day, rules.today);

  return parseDay(text, rules).value === day ? text : dayText(day);
}

/** "5 to 14 Jan", "28 Dec 2025 to 4 Jan 2026" */
export function dayRangeText({ from, to }: DayRange, today: LocalDay): string {
  const isThisYear = [from, to].every((day) => day.startsWith(today.slice(0, 4)));
  const write = (day: LocalDay) =>
    isThisYear ? shortDay(day) : `${shortDay(day)} ${day.slice(0, 4)}`;

  if (from === to) {
    return write(from);
  }

  const isOneMonth = from.slice(0, 7) === to.slice(0, 7);

  return `${isOneMonth ? Number(from.slice(8)) : write(from)} to ${write(to)}`;
}

function shortDay(day: LocalDay): string {
  return `${Number(day.slice(8))} ${MONTHS[Number(day.slice(5, 7)) - 1].slice(0, 3)}`;
}

function dayOrToday(day: LocalDay, today: LocalDay): string {
  return day === today ? 'today' : shortDay(day);
}

function readDay(text: string, rules: DateRules): LocalDay | null {
  const nearby: Record<string, number> = { yesterday: -1, today: 0, tomorrow: 1 };

  if (Object.hasOwn(nearby, text)) {
    return addDays(rules.today, nearby[text]);
  }

  const iso = ISO_DAY.exec(text);

  if (iso) {
    return toLocalDay(Number(iso[1]), Number(iso[2]), Number(iso[3]));
  }

  const written = text.replace(WEEKDAY_PREFIX, '');
  const numbers = NUMBERS.exec(written);

  if (numbers) {
    return withYear(Number(numbers[1]), Number(numbers[2]), numbers[3], rules);
  }

  const named = NAMED_MONTH.exec(written);
  const month = named ? monthNumber(named[2]) : null;

  return named && month ? withYear(Number(named[1]), month, named[3], rules) : null;
}

function monthNumber(name: string): number | null {
  const index = MONTHS.findIndex((month) => month.toLowerCase().startsWith(name));

  // "Sept" is the one common short form with four letters.
  return index < 0 ? null : index + 1;
}

/** Without a year it is the nearest such day that is allowed. */
function withYear(
  date: number,
  month: number,
  yearText: string | undefined,
  rules: DateRules,
): LocalDay | null {
  if (yearText !== undefined) {
    const year = Number(yearText);

    return toLocalDay(yearText.length === 2 ? 2000 + year : year, month, date);
  }

  const thisYear = Number(rules.today.slice(0, 4));
  const years = Array.from({ length: YEARS_AROUND * 2 + 1 }, (_, k) => thisYear - YEARS_AROUND + k);
  const days = years
    .map((year) => toLocalDay(year, month, date))
    .filter((day): day is LocalDay => day !== null)
    .sort((first, second) => distance(first, rules.today) - distance(second, rules.today));

  return days.find((day) => isAllowedDay(day, rules)) ?? days[0] ?? null;
}

function distance(day: LocalDay, today: LocalDay): number {
  return Math.abs(daysBetween(today, day));
}
