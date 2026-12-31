/** One entry of the list, or one request with its steps (boards F7, F8 and F13). */
import { Component, computed, inject, input, output, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

import { formatTime, localDay } from '../../../core/format/instant';
import { Connection, OFFLINE_REASON_ID } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import { Status } from '../../../shared/ui/feedback/status';
import { Icon } from '../../../shared/ui/icon/icon';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { printerLinks } from '../../printer/printer-links';
import type { Entry, Group } from '../data/activity-types';
import { ACTOR_ICONS, groupLook, resultLook } from '../data/entry-words';
import { groupKey } from '../data/feed-merge';
import { ACTOR_NAMES } from '../data/filter-words';
import { rowReason, undoneAtText } from '../data/undo-reasons';
import { Reason } from './reason';
import { Sentence } from './sentence';

export interface UndoAsked {
  entry: Entry;

  button: HTMLElement;
}

@Component({
  selector: 'li[appActivityRow]',
  imports: [Button, DemoMark, Icon, Reason, RouterLink, Sentence, Status],
  host: {
    class:
      'grid grid-cols-[auto_minmax(0,1fr)_auto] items-start gap-x-3 gap-y-1 border-line px-4 py-4 not-first:border-t min-[900px]:grid-cols-[56px_116px_minmax(0,1fr)_150px_116px] min-[900px]:px-5',
    tabindex: '0',
    '[attr.data-entry]': 'key()',
  },
  template: `
    <span class="b col-start-1 row-start-1">{{ time(first().occurred_at, last()) }}</span>

    <span class="m row g6 col-start-2 row-start-1">
      @if (icons[first().actor_type]; as icon) {
        <app-icon [name]="icon" />
      }

      {{ names[first().actor_type] }}
    </span>

    <span class="col-start-3 row-start-1 min-[900px]:col-start-4">
      @if (look(); as look) {
        <app-status [kind]="look.kind" [icon]="look.icon" [words]="look.words" />
      }
    </span>

    <div
      class="col-span-3 min-w-0 wrap-anywhere min-[900px]:col-span-1 min-[900px]:col-start-3 min-[900px]:row-start-1"
    >
      <p>
        <app-sentence [parts]="first().sentence" />

        <app-demo-mark class="ml-2" [demo]="group().sample" />
      </p>

      @if (hasSteps()) {
        <p class="s m">{{ group().step_count }} steps</p>

        @if (isOpen()) {
          <ol class="mt-3 border-t border-line">
            @for (step of group().steps; track step.id) {
              <li
                class="grid grid-cols-[48px_minmax(0,1fr)] gap-x-3 pt-3 min-[900px]:grid-cols-[48px_116px_minmax(0,1fr)]"
              >
                <span class="s m">{{ time(step.occurred_at) }}</span>

                <span class="s row g6">
                  @if (icons[step.actor_type]; as icon) {
                    <app-icon [name]="icon" />
                  }

                  {{ names[step.actor_type] }}
                </span>

                <div class="col-start-2 min-[900px]:col-start-3">
                  <app-sentence [parts]="step.sentence" />

                  @if (step.detail.length) {
                    <app-sentence class="s m block" [parts]="step.detail" />
                  }
                </div>
              </li>
            }
          </ol>
        }
      } @else {
        <p class="s m">
          <app-sentence [parts]="first().detail" />

          @if (cannotUndo(); as reason) {
            <app-reason class="ml-1" [reason]="reason" (openEntry)="showEntry.emit($event)" />
          }

          @if (first().undo.availability === 'undone' && first().undo.by_occurred_at; as at) {
            <button
              type="button"
              class="link ml-1 min-h-6 border-0 bg-transparent p-0"
              data-undone
              (click)="showEntry.emit(first().undo.by_event_id!)"
            >
              {{ undoneAt(at) }}
            </button>
          }
        </p>
      }
    </div>

    <div
      class="col-span-3 min-[900px]:col-span-1 min-[900px]:col-start-5 min-[900px]:row-start-1 min-[900px]:justify-self-end"
    >
      @if (hasSteps()) {
        <button
          type="button"
          class="btn sm quiet"
          [attr.aria-expanded]="isOpen()"
          (click)="isOpen.set(!isOpen())"
        >
          {{ isOpen() ? 'Hide steps' : 'Show steps' }}
        </button>
      }
      @if (printStep(); as step) {
        <button
          appButton
          small
          [unavailable]="connection.isOffline()"
          [reasonId]="offlineReason"
          (click)="askUndo($event, step)"
        >
          Undo
        </button>
      } @else if (!hasSteps() && answer(); as answer) {
        <a class="btn sm" [routerLink]="answer.link">{{ answer.words }}</a>
      } @else if (!hasSteps() && first().undo.availability === 'possible') {
        <button
          appButton
          small
          [unavailable]="connection.isOffline()"
          [reasonId]="offlineReason"
          (click)="askUndo($event)"
        >
          Undo
        </button>
      }
    </div>
  `,
})
export class ActivityRow {
  readonly group = input.required<Group>();

  readonly undo = output<UndoAsked>();

  /** "Undone at 18:02" and "corrected at 18:05" lead to the entry that did it. */
  readonly showEntry = output<string>();

  protected readonly connection = inject(Connection);

  protected readonly offlineReason = OFFLINE_REASON_ID;

  protected readonly icons = ACTOR_ICONS;

  protected readonly names = ACTOR_NAMES;

  protected readonly isOpen = signal(false);

  protected readonly key = computed(() => groupKey(this.group()));

  /** The step that asked: its sentence is the title of the group. */
  protected readonly first = computed(() => this.group().steps[0]);

  protected readonly last = computed(() => this.group().occurred_at);

  protected readonly hasSteps = computed(() => this.group().step_count > 1);

  protected readonly look = computed(() =>
    this.hasSteps() ? groupLook(this.group()) : resultLook(this.first()),
  );

  protected readonly cannotUndo = computed(() =>
    rowReason(this.first(), localDay(new Date().toISOString())!),
  );

  /** "Review" for an alert and "Say how it went" for a print, while it waits for the owner. */
  protected readonly answer = computed(() => {
    const entry = this.first();

    if (!entry.is_waiting) {
      return null;
    }

    const alert = entry.items.find((item) => item.kind === 'alert' && !item.is_gone);

    if (alert) {
      return { words: 'Review', link: `${printerLinks.alerts}/${alert.id}` };
    }

    const print = entry.items.find((item) => item.kind === 'attempt' && !item.is_gone);

    return print ? { words: 'Say how it went', link: printerLinks.confirmPrint(print.id) } : null;
  });

  protected undoneAt(instant: string): string {
    return undoneAtText(instant, localDay(new Date().toISOString())!);
  }

  protected readonly printStep = computed(() =>
    this.group().steps.find((step) => typeof step.facts['print_undo_id'] === 'string'),
  );
  protected askUndo(event: Event, entry: Entry = this.first()): void {
    this.undo.emit({ entry, button: event.currentTarget as HTMLElement });
  }

  /** A group stands at the time of its last step. */
  protected time(instant: string, instead?: string): string {
    return formatTime(instead ?? instant) ?? '';
  }
}
