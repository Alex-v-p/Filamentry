import { Component, computed, input, signal } from '@angular/core';

import { formatTime, localDay } from '../../../core/format/instant';
import { daysBetween } from '../../../shared/ui/forms/values/local-time';
import { Icon } from '../../../shared/ui/icon/icon';
import type { Visit } from '../data/plan-types';
import { timeText } from '../text/tentative';
import { dayMonth, shortDay } from '../text/when-text';

interface Line {
  day: string | null;
  dayLabel: string;
  time: string;
  visit: Visit;
}

/** "When you're needed" (D5, "Day timeline"): one line per thing to do, grouped by day. */
@Component({
  selector: 'app-visit-list',
  imports: [Icon],
  host: { class: 'col g8' },
  template: `
    <ol>
      @for (line of shown(); track $index) {
        <li
          class="grid grid-cols-[48px_minmax(72px,auto)_1fr] gap-2 py-2"
          [class.border-t]="$index > 0 && line.dayLabel"
          style="border-color: var(--line)"
        >
          <span class="b">{{ line.dayLabel }}</span>

          <span class="b">{{ line.time }}</span>

          <span class="min-w-0">
            @for (step of line.visit.steps; track $index) {
              <span class="block">{{ step }}</span>
            }

            @for (load of line.visit.loads ?? []; track $index) {
              <span class="row g6 s">
                <app-icon name="spool" />
                {{ load }}
              </span>
            }

            @if (line.visit.fitCheck) {
              <span class="st warn s">
                <app-icon name="ruler" />
                Fit check
              </span>
            }
          </span>
        </li>
      }
    </ol>

    @if (visits().length > limit()) {
      <button type="button" class="btn self-start" (click)="showAll.set(!showAll())">
        {{ showAll() ? 'Show less' : 'Show all ' + visits().length }}
      </button>
    }
  `,
})
export class VisitList {
  readonly visits = input.required<readonly Visit[]>();

  /** How many are shown before "Show all": 12, on a phone 4. */
  readonly limit = input(12);

  /** The planner's clock, for "Today" and for the date from the eighth day on. */
  readonly now = input<string | null>(null);

  protected readonly showAll = signal(false);

  private readonly lines = computed(() => {
    const today = localDay(this.now());
    let before: string | null = null;

    return this.visits().map((visit): Line => {
      const day = localDay(visit.at);
      const isNewDay = day !== before;

      before = day;

      let dayLabel = '';
      let time = timeText(formatTime(visit.at), visit.tentative ?? false, 'sentence');

      if (isNewDay && day !== null) {
        dayLabel = day === today ? 'Today' : shortDay(day);
      }

      if (day !== null && today !== null && daysBetween(today, day) >= 7) {
        time = `${time}, ${dayMonth(day)}`;
      }

      return { day, dayLabel, time, visit };
    });
  });

  protected readonly shown = computed(() =>
    this.showAll() ? this.lines() : this.lines().slice(0, this.limit()),
  );
}
