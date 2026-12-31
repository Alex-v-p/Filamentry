import { Component, computed, signal } from '@angular/core';
import { takeUntilDestroyed, toObservable } from '@angular/core/rxjs-interop';
import { Observable, catchError, of, switchMap, timer } from 'rxjs';

import { Button } from '../../button/button';
import { Chip } from '../../button/chip';
import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../surface';
import { DateRules, DayRange } from '../values/date-text';
import { LocalDay, addDays } from '../values/local-time';
import { countText } from '../values/whole-number-text';
import { Calendar } from './calendar';

export interface DateRangePanelData {
  rules: DateRules;
  range: DayRange | null;

  /** What the filter shows: `["print", "prints"]`. */
  noun: readonly [one: string, many: string];

  /** How many there are in a range; `null` is every day. */
  count: (range: DayRange | null) => Observable<number>;
}

/** Every day is `null`, which is a choice too. */
export interface ChosenRange {
  range: DayRange | null;
}

const COUNT_AFTER_MS = 250;

/** Quick choices, a calendar for two clicks, and Show, which applies (P6.2). Popover content. */
@Component({
  selector: 'app-date-range-panel',
  imports: [Button, Calendar, Chip, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame hidesTitle>
      <div class="flex flex-wrap items-center gap-1.5">
        @for (choice of quickChoices; track choice.text) {
          <button appChip [on]="isChosen(choice.range)" (click)="choose(choice.range)">
            {{ choice.text }}
          </button>
        }
      </div>

      <app-calendar [rules]="surface.data.rules" [range]="range()" (picked)="pick($event)" />

      <button appButton surfaceOther kind="quiet" small (click)="choose(null)">Clear</button>

      <button
        appButton
        surfaceMain
        kind="primary"
        small
        (click)="surface.close({ range: range() })"
      >
        {{ showText() }}
      </button>
    </app-surface-frame>
  `,
})
export class DateRangePanel {
  protected readonly surface = injectSurface<DateRangePanelData, ChosenRange>();

  protected readonly range = signal(this.surface.data.range);

  protected readonly quickChoices = quickRanges(this.surface.data.rules.today);

  /** After the first click the next one sets the end. */
  private readonly waitsForEnd = signal(false);

  private readonly count = signal<number | null>(null);

  protected readonly showText = computed(() => {
    const [one, many] = this.surface.data.noun;
    const count = this.count();

    return count === null ? `Show ${many}` : `Show ${countText(count)} ${count === 1 ? one : many}`;
  });

  constructor() {
    toObservable(this.range)
      .pipe(
        switchMap((range, index) =>
          timer(index === 0 ? 0 : COUNT_AFTER_MS).pipe(
            switchMap(() => this.surface.data.count(range)),
            catchError(() => of(null)),
          ),
        ),
        takeUntilDestroyed(),
      )
      .subscribe((count) => this.count.set(count));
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
