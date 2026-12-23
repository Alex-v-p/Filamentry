import {
  Component,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  inject,
  input,
  linkedSignal,
  output,
  viewChildren,
} from '@angular/core';

import { Button } from '../../button/button';
import { Icon } from '../../icon/icon';
import { DateRules, DayRange, MONTHS, isAllowedDay } from '../values/date-text';
import { LocalDay, addDays, toLocalDay, weekday } from '../values/local-time';

interface CalendarDay {
  day: LocalDay;
  date: number;
  label: string;
  isToday: boolean;
  isAllowed: boolean;
  isSelected: boolean;
  isBetween: boolean;
}

/** One month. Weeks start on Monday; days outside the month stay empty (P6.1, P6.2). */
@Component({
  selector: 'app-calendar',
  imports: [Button, Icon],
  templateUrl: './calendar.html',
  styles: `
    .week-grid {
      display: grid;
      grid-template-columns: repeat(7, minmax(0, 40px));
      justify-content: center;
    }

    .cell {
      height: 40px;
    }

    /* Phone form: targets as large as a 320 px wide screen allows. */
    @media (width < 900px) {
      .week-grid {
        grid-template-columns: repeat(7, minmax(0, 44px));
      }

      .cell {
        height: 44px;
      }
    }
  `,
})
export class Calendar {
  readonly rules = input.required<DateRules>();

  readonly selected = input<LocalDay | null>(null);

  readonly range = input<DayRange | null>(null);

  readonly picked = output<LocalDay>();

  protected readonly weekdays = [
    { short: 'Mo', name: 'Monday' },
    { short: 'Tu', name: 'Tuesday' },
    { short: 'We', name: 'Wednesday' },
    { short: 'Th', name: 'Thursday' },
    { short: 'Fr', name: 'Friday' },
    { short: 'Sa', name: 'Saturday' },
    { short: 'Su', name: 'Sunday' },
  ];

  /** The one day that Tab reaches; the arrow keys move it. */
  protected readonly current = linkedSignal<LocalDay>(
    () => this.selected() ?? this.range()?.to ?? this.rules().today,
  );

  protected readonly title = computed(() => monthTitle(this.current(), 0));

  protected readonly previousTitle = computed(() => monthTitle(this.current(), -1));

  protected readonly nextTitle = computed(() => monthTitle(this.current(), 1));

  /** Rows of seven; `null` where the month hasn't started yet or is over. */
  protected readonly weeks = computed(() => {
    const first = `${this.current().slice(0, 7)}-01`;
    const cells: (CalendarDay | null)[] = Array.from({ length: weekday(first) }, () => null);

    for (let day = first; day.slice(0, 7) === first.slice(0, 7); day = addDays(day, 1)) {
      cells.push(this.describe(day));
    }

    while (cells.length % 7 !== 0) {
      cells.push(null);
    }

    return Array.from({ length: cells.length / 7 }, (_, week) =>
      cells.slice(week * 7, week * 7 + 7),
    );
  });

  private readonly dayButtons = viewChildren<ElementRef<HTMLButtonElement>>('dayButton');

  private readonly injector = inject(Injector);

  focusCurrent(): void {
    this.dayButtons()
      .find((button) => button.nativeElement.tabIndex === 0)
      ?.nativeElement.focus({ preventScroll: true });
  }

  protected showMonth(step: number): void {
    this.current.set(sameDateInMonth(this.current(), step));
  }

  protected pick(day: CalendarDay): void {
    this.current.set(day.day);

    if (day.isAllowed) {
      this.picked.emit(day.day);
    }
  }

  protected move(event: KeyboardEvent): void {
    const target = this.targetOf(event.key);

    if (target === null) {
      return;
    }

    event.preventDefault();
    this.current.set(target);
    afterNextRender(() => this.focusCurrent(), { injector: this.injector });
  }

  private targetOf(key: string): LocalDay | null {
    const day = this.current();

    switch (key) {
      case 'ArrowLeft':
        return addDays(day, -1);
      case 'ArrowRight':
        return addDays(day, 1);
      case 'ArrowUp':
        return addDays(day, -7);
      case 'ArrowDown':
        return addDays(day, 7);
      case 'Home':
        return addDays(day, -weekday(day));
      case 'End':
        return addDays(day, 6 - weekday(day));
      case 'PageUp':
        return sameDateInMonth(day, -1);
      case 'PageDown':
        return sameDateInMonth(day, 1);
      default:
        return null;
    }
  }

  private describe(day: LocalDay): CalendarDay {
    const range = this.range();
    const isToday = day === this.rules().today;
    const date = Number(day.slice(8));
    const name = `${date} ${MONTHS[Number(day.slice(5, 7)) - 1]}`;

    return {
      day,
      date,
      label: isToday ? `${name}, today` : name,
      isToday,
      isAllowed: isAllowedDay(day, this.rules()),
      isSelected: day === this.selected() || day === range?.from || day === range?.to,
      isBetween: !!range && day > range.from && day < range.to,
    };
  }
}

/** The same date in another month, or that month's last day. */
function sameDateInMonth(day: LocalDay, step: number): LocalDay {
  const months = Number(day.slice(0, 4)) * 12 + Number(day.slice(5, 7)) - 1 + step;
  const year = Math.floor(months / 12);
  const month = (months % 12) + 1;
  const dates = [Number(day.slice(8)), 30, 29, 28];

  return dates.map((date) => toLocalDay(year, month, date)).find((found) => found !== null)!;
}

function monthTitle(day: LocalDay, step: number): string {
  const [year, month] = sameDateInMonth(day, step).split('-').map(Number);

  return `${MONTHS[month - 1]} ${year}`;
}
