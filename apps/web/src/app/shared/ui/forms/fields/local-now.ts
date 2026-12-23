import { Signal, computed, inject } from '@angular/core';

import { Clock } from '../../../../core/format/clock';
import { ServerClock } from '../../../../core/format/server-clock';
import { LocalMoment, localMoment } from '../values/local-time';

/** Today and the time now in the owner's time zone, by the server's clock. */
export function injectLocalNow(): Signal<LocalMoment> {
  const clock = inject(Clock);
  const serverClock = inject(ServerClock);

  return computed(() => localMoment(clock.now() + serverClock.offsetMs()), {
    equal: (first, second) => first.day === second.day && first.time === second.time,
  });
}
