import { Component, computed, input } from '@angular/core';

import { TotalsView, countText, gramsText, whenText } from './words';

/** The totals of a plan, beside those of the plan it would replace (board K10). */
@Component({
  selector: 'app-plan-totals',
  host: { class: 'block' },
  template: `
    <table class="t">
      @if (before()) {
        <thead>
          <tr>
            <th scope="col"><span class="sr-only">Total</span></th>

            <th scope="col">Your plan</th>

            <th scope="col">New plan</th>
          </tr>
        </thead>
      }

      <tbody>
        @for (line of lines(); track line.name) {
          <tr>
            <th scope="row">{{ line.name }}</th>

            @if (before()) {
              <td>{{ line.before }}</td>
            }

            <td>{{ line.now }}</td>
          </tr>
        }
      </tbody>
    </table>
  `,
})
export class PlanTotals {
  readonly totals = input.required<TotalsView>();

  readonly before = input<TotalsView | null>(null);

  /** The two plans are on two clocks, so their dates have the year. */
  readonly withYear = input(false);

  protected readonly lines = computed(() => {
    const now = this.totals();
    const before = this.before();
    const line = (name: string, value: (totals: TotalsView) => string) => ({
      name,
      now: value(now),
      before: before ? value(before) : '',
    });

    return [
      line('Off the bed', (totals) => whenText(totals.off_bed_at, this.withYear())),
      line('Visits', (totals) => countText(totals.visits)),
      line('Prints that end at night', (totals) => countText(totals.night_ends)),
      line('Spools to load', (totals) => countText(totals.spool_loads)),
      line('Filament reserved', (totals) => gramsText(totals.reserved_g)),
    ];
  });
}
