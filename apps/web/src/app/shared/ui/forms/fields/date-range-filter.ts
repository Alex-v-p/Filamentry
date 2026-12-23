import { Component, computed, input, model } from '@angular/core';
import { Observable } from 'rxjs';

import { FilterChip } from '../../lists/filter-chip';
import { ChosenRange, DateRangePanel, DateRangePanelData } from '../pickers/date-range-panel';
import { createPicker } from '../pickers/form-surfaces';
import { DayRange, dayRangeText } from '../values/date-text';
import { LocalDay } from '../values/local-time';
import { injectLocalNow } from './local-now';

const YEARS_BACK = 5;

/** The filter "Printed between" as a chip; an applied range stands in it with an X (P6.2). */
@Component({
  selector: 'app-date-range-filter',
  imports: [FilterChip],
  host: { class: 'inline-flex' },
  template: `
    <app-filter-chip
      [label]="label()"
      [values]="rangeText() ? [rangeText()] : []"
      [expanded]="picker.isOpen()"
      (open)="open($event)"
      (remove)="range.set(null)"
    />
  `,
})
export class DateRangeFilter {
  readonly range = model<DayRange | null>(null);

  /** Without a range: "Printed between". */
  readonly label = input.required<string>();

  /** Before the range: "Printed" in "Printed 5 to 14 Jan". */
  readonly verb = input.required<string>();

  readonly noun = input.required<readonly [one: string, many: string]>();

  readonly count = input.required<(range: DayRange | null) => Observable<number>>();

  protected readonly picker = createPicker();

  private readonly now = injectLocalNow();

  protected readonly rangeText = computed(() => {
    const range = this.range();

    return range ? `${this.verb()} ${dayRangeText(range, this.now().day)}` : '';
  });

  protected async open(origin: HTMLElement): Promise<void> {
    const today = this.now().day;
    const applied = await this.picker.open((surfaces) =>
      surfaces.open<DateRangePanel, DateRangePanelData, ChosenRange>(DateRangePanel, {
        kind: 'popover',
        belongsToField: true,
        title: this.label(),
        origin,
        data: {
          rules: { today, earliest: yearsBefore(today, YEARS_BACK) },
          range: this.range(),
          noun: this.noun(),
          count: this.count(),
        },
      }),
    );

    if (applied) {
      this.range.set(applied.range);
    }
  }
}

function yearsBefore(day: LocalDay, years: number): LocalDay {
  // 29 February has no counterpart in most years.
  const date = day.endsWith('-02-29') ? '-02-28' : day.slice(4);

  return `${Number(day.slice(0, 4)) - years}${date}`;
}
