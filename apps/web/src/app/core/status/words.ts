/* Sizes and days as storage and backup say them (docs/design/D9.md, "What is where"). */
import { formatTime, localDay } from '../format/instant';
import { MONTHS } from '../../shared/ui/forms/values/date-text';

const DAY_MS = 86_400_000;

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

  return megabytes < 1000 ? `${megabytes} MB` : `${Math.round((bytes / GIGABYTE) * 10) / 10} GB`;
}

/** Calendar days in the app's time zone from the day of `value` to today; null if unknown. */
export function daysAgo(value: string, nowMs: number): number | null {
  const day = localDay(value);
  const today = localDay(new Date(nowMs).toISOString());

  return day === null || today === null
    ? null
    : Math.round((Date.parse(today) - Date.parse(day)) / DAY_MS);
}

/** "today", "yesterday", "13 January", with the year when it isn't this one. */
export function dayWords(value: string, nowMs: number): string {
  const ago = daysAgo(value, nowMs);

  if (ago === 0) {
    return 'today';
  }

  if (ago === 1) {
    return 'yesterday';
  }

  return dateWords(value, nowMs);
}

/** "13 January", also for yesterday, with the year when it isn't this one. */
export function dateWords(value: string, nowMs: number): string {
  const day = localDay(value) ?? '';
  const thisYear = localDay(new Date(nowMs).toISOString())?.slice(0, 4);
  const year = day.slice(0, 4) === thisYear ? '' : ` ${day.slice(0, 4)}`;

  return `${Number(day.slice(8))} ${MONTHS[Number(day.slice(5, 7)) - 1]}${year}`;
}

/** "today, 03:00", or with another word between them: "today at 03:00". */
export function momentText(value: string, nowMs: number, between = ', '): string {
  return `${dayWords(value, nowMs)}${between}${formatTime(value)}`;
}
