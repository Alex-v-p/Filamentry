/*
 * Swap hours against the sleep hours, per real night, in the words of docs/design/D9.md (F17.18 and
 * F17.20). The server checks the same and has the last word.
 */
import type { HoursRow } from '../../../shared/ui/forms/values/hours';
import { minutesOf } from '../../../shared/ui/forms/values/local-time';

const DAY_MINUTES = 24 * 60;

/** Which end of the hours lies in a night; null when they don't meet one. */
function clashOf(row: HoursRow, sleep: HoursRow): 'start' | 'end' | null {
  const span = ({ from, to }: HoursRow) => {
    const first = minutesOf(from);
    const last = minutesOf(to);

    return { first, last: last > first ? last : last + DAY_MINUTES };
  };
  const hours = span(row);
  const night = span(sleep);

  for (const shift of [-DAY_MINUTES, 0, DAY_MINUTES]) {
    const first = night.first + shift;

    if (hours.first < night.last + shift && first < hours.last) {
      return first <= hours.first ? 'start' : 'end';
    }
  }

  return null;
}

export function asleepAtStart(sleepUntil: string): string {
  return `You’re asleep until ${sleepUntil}. Start then or later, or change your sleep hours.`;
}

export function asleepAtEnd(sleepFrom: string): string {
  return `You’re asleep from ${sleepFrom}. End then or earlier, or change your sleep hours.`;
}

/** The message under the hours that were changed into the night. */
export function awakeMistake(rows: readonly HoursRow[], sleep: HoursRow): string | null {
  for (const row of rows) {
    const clash = clashOf(row, sleep);

    if (clash === 'start') {
      return asleepAtStart(sleep.to);
    }

    if (clash === 'end') {
      return asleepAtEnd(sleep.from);
    }
  }

  return null;
}

/** The message under changed sleep hours, naming the line that they now cover. */
export function sleepMistake(
  weekday: readonly HoursRow[],
  weekend: readonly HoursRow[],
  sleep: HoursRow,
): string | null {
  const groups = [
    { name: 'weekday', rows: weekday },
    { name: 'weekend', rows: weekend },
  ];

  for (const { name, rows } of groups) {
    for (const row of rows) {
      const clash = clashOf(row, sleep);

      if (clash === 'end') {
        return `Your ${name} hours run until ${row.to}. Change those first, or choose a later time.`;
      }

      if (clash === 'start') {
        return `Your ${name} hours start at ${row.from}. Change those first, or choose an earlier time.`;
      }
    }
  }

  return null;
}
