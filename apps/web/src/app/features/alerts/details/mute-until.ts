/** The choices of "how long" (C21.1), on the clock of the present printer source. */
import { localDay, parseInstant } from '../../../core/format/instant';

export type MuteChoice = 'hour' | 'morning' | 'print' | 'until_on';

const HOUR_MS = 3_600_000;

/** The next 07:00 in the owner's time zone, also across a change of the clocks. */
export function nextSeven(nowMs: number): number {
  const sevenOn = (dayOffsetMs: number) => {
    const day = localDay(new Date(nowMs + dayOffsetMs).toISOString())!;

    // Brussels is one or two hours ahead of UTC.
    for (const hour of ['05', '06']) {
      const moment = parseInstant(`${day}T${hour}:00:00Z`)!;

      if (timeInBrussels(moment) === '07:00') {
        return moment;
      }
    }

    return parseInstant(`${day}T06:00:00Z`)!;
  };

  const today = sevenOn(0);

  return today > nowMs ? today : sevenOn(24 * HOUR_MS);
}

/** "Until 07:00" before seven, else "Until tomorrow 07:00". */
export function morningWords(nowMs: number): string {
  const isSameDay =
    localDay(new Date(nextSeven(nowMs)).toISOString()) === localDay(new Date(nowMs).toISOString());

  return isSameDay ? 'Until 07:00' : 'Until tomorrow 07:00';
}

export function muteRequest(choice: MuteChoice, nowMs: number, attemptId: string | null) {
  switch (choice) {
    case 'hour':
      return { until: new Date(nowMs + HOUR_MS).toISOString() };
    case 'morning':
      return { until: new Date(nextSeven(nowMs)).toISOString() };
    case 'print':
      return { attempt_id: attemptId };
    case 'until_on':
      return {};
  }
}

function timeInBrussels(milliseconds: number): string {
  return new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Europe/Brussels',
    hour: '2-digit',
    minute: '2-digit',
  }).format(milliseconds);
}
