/** "Choose dates" (board F11.3): the shared calendar with its own buttons. */
import { throwError } from 'rxjs';

import type { DayRange } from '../../../shared/ui/forms/values/date-text';
import type { LocalDay } from '../../../shared/ui/forms/values/local-time';
import {
  ChosenRange,
  DateRangePanel,
  DateRangePanelData,
} from '../../../shared/ui/forms/pickers/date-range-panel';
import type { SurfaceOpener } from '../../../shared/ui/surface';

/** Null when the window was closed without a choice. */
export async function chooseDates(
  surfaces: SurfaceOpener,
  origin: HTMLElement,
  today: LocalDay,
  range: DayRange | null,
): Promise<ChosenRange | null> {
  const ref = surfaces.open<DateRangePanel, DateRangePanelData, ChosenRange>(DateRangePanel, {
    kind: 'popover',
    belongsToField: true,
    title: 'Choose dates',
    origin,
    data: {
      rules: { today, latest: today },
      range,
      // No count is asked, so the button reads "Show these days" (D9).
      noun: ['this day', 'these days'],
      count: () => throwError(() => new Error('Not counted')),
    },
  });

  return (await ref.closed) ?? null;
}
