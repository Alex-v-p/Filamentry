import { Component, ElementRef, computed, input, model, viewChild } from '@angular/core';
import { Observable } from 'rxjs';

import { Icon } from '../../icon/icon';
import { DateRangePanel, DateRangePanelData } from '../pickers/date-range-panel';
import { createPicker } from '../pickers/form-surfaces';
import { DayRange, dayRangeText } from '../values/date-text';
import { LocalDay } from '../values/local-time';
import { injectLocalNow } from './local-now';

const YEARS_BACK = 5;

/** The filter "Printed between" as a chip; an applied range stands in it with an X (P6.2). */
@Component({
  selector: 'app-date-range-filter',
  imports: [Icon],
  host: { class: 'inline-flex' },
  template: `
    <button
      #control
      type="button"
      class="chip"
      aria-haspopup="dialog"
      [class]="rangeText() ? 'rounded-r-none border-r-0' : ''"
      [class.bg-hover]="picker.isOpen()"
      [attr.aria-expanded]="picker.isOpen()"
      [attr.aria-label]="rangeText() ? 'Change filter: ' + rangeText().toLowerCase() : null"
      (click)="open()"
    >
      {{ rangeText() || label() }}
      <app-icon name="down" [size]="15" />
    </button>

    @if (rangeText()) {
      <button
        type="button"
        class="chip rounded-l-none pr-[11px] pl-[9px]"
        [attr.aria-label]="'Remove filter: ' + rangeText().toLowerCase()"
        (click)="remove()"
      >
        <app-icon name="x" [size]="15" />
      </button>
    }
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

  private readonly control = viewChild.required<ElementRef<HTMLButtonElement>>('control');

  protected open(): void {
    const today = this.now().day;
    const data: DateRangePanelData = {
      rules: { today, earliest: yearsBefore(today, YEARS_BACK) },
      range: this.range(),
      noun: this.noun(),
      count: this.count(),
      apply: (range) => {
        this.range.set(range);
        void this.picker.close();
      },
    };

    this.picker.open(DateRangePanel, {
      kind: 'popover',
      title: this.label(),
      origin: this.control().nativeElement,
      data,
    });
  }

  protected remove(): void {
    this.range.set(null);
    // The X is about to go.
    this.control().nativeElement.focus();
  }
}

function yearsBefore(day: LocalDay, years: number): LocalDay {
  // 29 February has no counterpart in most years.
  const date = day.endsWith('-02-29') ? '-02-28' : day.slice(4);

  return `${Number(day.slice(0, 4)) - years}${date}`;
}
