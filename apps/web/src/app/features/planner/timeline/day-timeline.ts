import { Component, input } from '@angular/core';

import type { SwapHours, TimelineBar } from '../data/plan-types';

/** The day by day picture of a plan (D5, "Day timeline"). Draws nothing yet (PL8). */
@Component({
  selector: 'app-day-timeline',
  template: '',
})
export class DayTimeline {
  readonly bars = input.required<readonly TimelineBar[]>();

  readonly hours = input.required<readonly SwapHours[]>();

  /** Where the line "now" stands; null without one, as in a proposal for later. */
  readonly nowAt = input<string | null>(null);

  /** What the picture says in words. */
  readonly description = input.required<string>();
}
