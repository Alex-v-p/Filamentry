/* Moments in words, relative to the supplied clock. */
import { calendarDay, formatTime, joinDayAndTime } from '../../../core/format/instant';

export function momentWords(value: string, nowMs: number, separator = ' '): string {
  const day = calendarDay(value, nowMs);

  return (
    joinDayAndTime(
      day,
      formatTime(value),
      day === 'today' || day === 'tomorrow' ? separator : ', ',
    ) ?? ''
  );
}
