/* Sizes and days as storage and backup say them (docs/design/D9.md, "What is where"). */
import { groupThousands } from '../../shared/ui/numbers/amounts';
import {
  calendarDate,
  calendarDay,
  calendarDistance,
  formatTime,
  joinDayAndTime,
} from '../format/instant';

const MEGABYTE = 1_000_000;

const GIGABYTE = 1_000_000_000;

/** MB below 1,000 MB, then GB with one decimal; 1 MB is 1,000,000 bytes. */
export function sizeText(bytes: number): string {
  if (bytes === 0) {
    return '0 MB';
  }

  if (bytes < MEGABYTE) {
    return 'Less than 1 MB';
  }

  const megabytes = Math.round(bytes / MEGABYTE);

  if (megabytes < 1000) {
    return `${megabytes} MB`;
  }

  const gigabytes = Math.round((bytes / GIGABYTE) * 10) / 10;

  return `${groupThousands(String(gigabytes))} GB`;
}

/** Calendar days in the app's time zone from the day of `value` to today. */
export function daysAgo(value: string, nowMs: number): number | null {
  const distance = calendarDistance(value, nowMs);

  return distance === null ? null : 0 - distance;
}

export function dayWords(value: string, nowMs: number): string {
  return calendarDay(value, nowMs) ?? 'Unknown';
}

export function dateWords(value: string, nowMs: number): string {
  return calendarDate(value, nowMs) ?? 'Unknown';
}

/** "today, 03:00", or with another word between them: "today at 03:00". */
export function momentText(value: string, nowMs: number, between = ', '): string {
  return joinDayAndTime(calendarDay(value, nowMs), formatTime(value), between) ?? 'Unknown';
}
