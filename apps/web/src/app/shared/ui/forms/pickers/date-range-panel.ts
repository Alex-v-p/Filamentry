import { Component, afterNextRender, computed, signal, viewChild } from '@angular/core';
import { takeUntilDestroyed, toObservable } from '@angular/core/rxjs-interop';
import { Observable, catchError, of, switchMap, timer } from 'rxjs';

import { Button } from '../../button/button';
import { Chip } from '../../button/chip';
import { DateRules, DayRange } from '../values/date-text';
import { LocalDay, addDays } from '../values/local-time';
import { countText } from '../values/whole-number-text';
import { Calendar } from './calendar';
import { injectSurfaceData } from './form-surfaces';

export interface DateRangePanelData {
  rules: DateRules;
  range: DayRange | null;

  /** What the filter shows: `["print", "prints"]`. */
  noun: readonly [one: string, many: string];

  /** How many there are in a range; `null` is every day. */
  count: (range: DayRange | null) => Observable<number>;
  apply: (range: DayRange | null) => void;
}

const COUNT_AFTER_MS = 250;

/** Quick choices, a calendar for two clicks, and Show, which applies (P6.2). Popover content. */
@Component({
  selector: 'app-date-range-panel',
  imports: [Button, Calendar, Chip],
  template: `
    <div class="flex flex-col gap-3">
      <div class="flex flex-wrap items-center gap-1.5">
        @for (choice of quickChoices; track choice.text) {
          <button appChip [on]="isChosen(choice.range)" (click)="choose(choice.range)">
            {{ choice.text }}
          </button>
        }
      </div>

      <app-calendar [rules]="data.rules" [range]="range()" (picked)="pick($event)" />

      <div class="flex items-center justify-between gap-3">
        <button appButton kind="quiet" small (click)="choose(null)">Clear</button>

        <button appButton kind="primary" small (click)="data.apply(range())">
          {{ showText() }}
        </button>
      </div>
    </div>
  `,
})
export class DateRangePanel {
  protected readonly data = injectSurfaceData<DateRangePanelData>();

  protected readonly range = signal(this.data.range);

  protected readonly quickChoices = quickRanges(this.data.rules.today);

  /** After the first click the next one sets the end. */
  private readonly waitsForEnd = signal(false);

  private readonly count = signal<number | null>(null);

  protected readonly showText = computed(() => {
    const [one, many] = this.data.noun;
    const count = this.count();

    return count === null ? `Show ${many}` : `Show ${countText(count)} ${count === 1 ? one : many}`;
  });

  private readonly calendar = viewChild.required(Calendar);

  constructor() {
    toObservable(this.range)
      .pipe(
        switchMap((range, index) =>
          timer(index === 0 ? 0 : COUNT_AFTER_MS).pipe(
            switchMap(() => this.data.count(range)),
            catchError(() => of(null)),
          ),
        ),
        takeUntilDestroyed(),
      )
      .subscribe((count) => this.count.set(count));

    afterNextRender(() => this.calendar().focusCurrent());
  }

  protected isChosen(choice: DayRange): boolean {
    const range = this.range();

    return range?.from === choice.from && range.to === choice.to;
  }

  protected choose(range: DayRange | null): void {
    this.waitsForEnd.set(false);
    this.range.set(range);
  }

  protected pick(day: LocalDay): void {
    const start = this.range()?.from;

    if (this.waitsForEnd() && start && day >= start) {
      this.choose({ from: start, to: day });
      return;
    }

    // Also when the second click is before the first one: that day becomes the new start.
    this.waitsForEnd.set(true);
    this.range.set({ from: day, to: day });
  }
}

function quickRanges(today: LocalDay): { text: string; range: DayRange }[] {
  return [
    { text: 'Last 7 days', range: { from: addDays(today, -6), to: today } },
    { text: 'Last 30 days', range: { from: addDays(today, -29), to: today } },
    { text: 'This year', range: { from: `${today.slice(0, 4)}-01-01`, to: today } },
  ];
}
