import { signal } from '@angular/core';

import { PickResult, SurfaceOpener, SurfaceRef, openPickList } from '../../surface';
import { LocalTime, minutesOf, timeOfMinutes } from '../values/local-time';

const LIST_STEP_MINUTES = 15;
const DAY_MINUTES = 24 * 60;

export interface TimeListOptions {
  label: string;

  /** The field: the list opens below it. */
  origin: HTMLElement;

  selected: LocalTime | null;

  /** Where the list opens when no time is chosen. */
  now: LocalTime;

  /** An end may be 24:00. */
  isEnd: boolean;

  /** The field takes over what is typed while its list is open. */
  typeInstead: (typed: string) => void;
}

/** The times per 15 minutes. It opens at the current value, else at the last quarter before now. */
export function openTimeList(
  surfaces: SurfaceOpener,
  { label, origin, selected, now, isEnd, typeInstead }: TimeListOptions,
): SurfaceRef<PickResult<LocalTime>> {
  const last = isEnd ? DAY_MINUTES : DAY_MINUTES - LIST_STEP_MINUTES;
  const times = Array.from({ length: last / LIST_STEP_MINUTES + 1 }, (_, index) => {
    const time = timeOfMinutes(index * LIST_STEP_MINUTES);

    return { value: time, text: time };
  });
  const start = minutesOf(selected ?? now);

  return openPickList(surfaces, {
    title: label,
    origin,
    state: signal({ status: 'ready', options: times }),
    chosen: selected ?? undefined,
    startAt: timeOfMinutes(start - (start % LIST_STEP_MINUTES)),
    searchable: false,
    typeInstead,
  });
}
