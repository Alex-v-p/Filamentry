import { Pipe, PipeTransform, inject } from '@angular/core';

import { formatAge } from './age';
import { Clock } from './clock';
import { BoxSize, formatDimensions } from './dimensions';
import { formatDuration } from './duration';
import { formatGrams } from './grams';
import { formatDate, formatDateTime, formatTime } from './instant';
import { ServerClock } from './server-clock';

/** Shown for a missing value. A template can pass its own wording as the last argument. */
const UNKNOWN_TEXT = 'Unknown';

@Pipe({ name: 'grams' })
export class GramsPipe implements PipeTransform {
  transform(value: string | null | undefined, unknown = UNKNOWN_TEXT): string {
    return formatGrams(value) ?? unknown;
  }
}

@Pipe({ name: 'duration' })
export class DurationPipe implements PipeTransform {
  transform(seconds: number | null | undefined, unknown = UNKNOWN_TEXT): string {
    return formatDuration(seconds) ?? unknown;
  }
}

@Pipe({ name: 'localDate' })
export class LocalDatePipe implements PipeTransform {
  transform(value: string | null | undefined, unknown = UNKNOWN_TEXT): string {
    return formatDate(value) ?? unknown;
  }
}

@Pipe({ name: 'localTime' })
export class LocalTimePipe implements PipeTransform {
  transform(value: string | null | undefined, unknown = UNKNOWN_TEXT): string {
    return formatTime(value) ?? unknown;
  }
}

@Pipe({ name: 'localDateTime' })
export class LocalDateTimePipe implements PipeTransform {
  transform(value: string | null | undefined, unknown = UNKNOWN_TEXT): string {
    return formatDateTime(value) ?? unknown;
  }
}

@Pipe({ name: 'dimensions' })
export class DimensionsPipe implements PipeTransform {
  transform(
    size: BoxSize | null | undefined,
    unit: 'mm' | null | undefined,
    unknown = UNKNOWN_TEXT,
  ): string {
    return formatDimensions(size, unit)?.text ?? unknown;
  }
}

/** Impure, so that the text follows the shared clock. */
@Pipe({ name: 'age', pure: false })
export class AgePipe implements PipeTransform {
  private readonly clock = inject(Clock);

  private readonly serverClock = inject(ServerClock);

  transform(value: string | null | undefined, unknown = UNKNOWN_TEXT): string {
    const serverNow = this.clock.now() + this.serverClock.offsetMs();

    return formatAge(value, serverNow) ?? unknown;
  }
}
