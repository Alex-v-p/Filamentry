import { signal } from '@angular/core';

import { LocalTime, minutesOf, timeOfMinutes } from '../values/local-time';
import { PickListData } from './pick-list';

const LIST_STEP_MINUTES = 15;
const DAY_MINUTES = 24 * 60;

interface TimeListOptions {
  label: string;
  selected: LocalTime | null;

  /** Where the list opens when no time is chosen. */
  now: LocalTime;
  isEnd: boolean;
  choose: (time: LocalTime) => void;
  typeInstead: (key: string) => void;
  leave: () => void;
}

/** The times per 15 minutes. It opens at the current value, else at the last quarter before now. */
export function timeListData(options: TimeListOptions): PickListData<LocalTime> {
  const { selected, now, isEnd, ...rest } = options;
  const last = isEnd ? DAY_MINUTES : DAY_MINUTES - LIST_STEP_MINUTES;
  const times = Array.from({ length: last / LIST_STEP_MINUTES + 1 }, (_, index) => {
    const time = timeOfMinutes(index * LIST_STEP_MINUTES);

    return { value: time, text: time };
  });
  const start = minutesOf(selected ?? now);

  return {
    ...rest,
    options: signal(times),
    status: signal('ready'),
    selected,
    startAt: timeOfMinutes(start - (start % LIST_STEP_MINUTES)),
    search: false,
  };
}
