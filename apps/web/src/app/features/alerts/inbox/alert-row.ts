import { Component, computed, inject, input, output } from '@angular/core';
import { RouterLink } from '@angular/router';

import { DemoState } from '../../../core/demo/demo-state';
import { Icon } from '../../../shared/ui/icon/icon';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { alertLinks } from '../data/alert-links';
import type { InboxRow } from '../data/alert-types';
import { keepAlertUnits, rowMark, rowState } from '../text/alert-text';
import { fullTime, rowTime } from '../text/alert-time';
import { AlertAction } from './alert-action';

/** These buttons stand in the row itself (board C39); everything else is behind "Details". */
const ROW_ACTIONS = ['review', 'open_plan', 'say_how_it_went', 'enter_filament'];

export function pictureUrl(pictureId: string): string {
  return `/api/v1/alerts/pictures/${pictureId}`;
}

/**
 * One alert in a list. The title is the link and covers the whole row; the button is a second
 * stop for Tab.
 */
@Component({
  selector: 'app-alert-row',
  imports: [AlertAction, DemoMark, Icon, RouterLink],
  host: {
    class:
      'border-line relative flex flex-wrap items-center gap-x-4 gap-y-2 border-b p-4 last:border-b-0',
  },
  template: `
    @if (selecting()) {
      <label class="check relative z-10">
        <input
          type="checkbox"
          [checked]="selected()"
          [attr.aria-label]="'Select ' + row().title"
          (click)="ticked.emit($any($event).shiftKey)"
        />
      </label>
    }

    <span class="w-3 flex-none">
      @if (row().is_new) {
        <span class="bg-ink block h-2.5 w-2.5 rounded-full" aria-hidden="true"></span>
        <span class="sr">Not handled.</span>
      }
    </span>

    <span class="tile grid h-16 w-24 flex-none place-items-center overflow-hidden max-sm:hidden">
      @if (picture(); as url) {
        <img class="h-full w-full object-cover" alt="" loading="lazy" [src]="url" />
      } @else {
        <span class="st" [class]="mark().tone">
          <app-icon [name]="mark().icon" />
        </span>
      }
    </span>

    <span class="min-w-48 flex-1">
      @if (picture()) {
        <a class="link after:absolute after:inset-0" [routerLink]="reviewLink()">
          {{ keepUnits(row().title) }}
        </a>
      } @else {
        <a
          class="link after:absolute after:inset-0"
          [href]="'/alerts?details=' + row().id"
          (click)="open($event)"
        >
          {{ keepUnits(row().title) }}
        </a>
      }

      <app-demo-mark class="ml-2" [demo]="row().is_demo" />

      @if (row().text) {
        <span class="s m block [overflow-wrap:anywhere]">{{ keepUnits(row().text) }}</span>
      }
    </span>

    <span class="w-40">
      @if (state(); as state) {
        <span class="st" [class]="state.tone">
          <app-icon [name]="state.icon" />
          {{ state.words }}
        </span>
      }
    </span>

    <span
      class="s m"
      [class.w-32]="showsDay() || !row().is_today"
      [class.w-12]="!showsDay() && row().is_today"
    >
      {{ time() }}
    </span>

    <span class="flex w-28 justify-end">
      @if (hasRowAction()) {
        <app-alert-action [row]="row()" />
      } @else {
        <button type="button" class="btn sm relative z-10" (click)="open($event)">Details</button>
      }
    </span>
  `,
})
export class AlertRow {
  private readonly demoState = inject(DemoState);

  protected readonly keepUnits = keepAlertUnits;

  readonly row = input.required<InboxRow>();

  /** In the filtered list: the day stands with the time. */
  readonly showsDay = input(false);

  readonly selecting = input(false);

  readonly selected = input(false);

  /** With Shift held for a range. */
  readonly ticked = output<boolean>();

  readonly details = output<HTMLElement>();

  protected readonly state = computed(() => rowState(this.row()));

  protected readonly mark = computed(() => rowMark(this.row()));

  protected readonly picture = computed(() => {
    const picture = this.row().picture;

    return picture && !picture.gone_at ? pictureUrl(picture.id) : null;
  });

  protected readonly reviewLink = computed(() => alertLinks.review(this.row().id));

  protected readonly time = computed(() => {
    const row = this.row();

    return this.showsDay()
      ? fullTime(row.started_at, row.is_demo && this.demoState.usesFullDates())
      : rowTime(row);
  });

  protected readonly hasRowAction = computed(() => ROW_ACTIONS.includes(this.row().action ?? ''));

  protected open(event: Event): void {
    event.preventDefault();
    this.details.emit(event.currentTarget as HTMLElement);
  }
}
