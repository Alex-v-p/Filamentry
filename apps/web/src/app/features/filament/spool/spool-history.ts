/** "What went on and off": the server's lines, newest first, 24 at a time (H1, H24, H40). */
import { Component, computed, inject, input, output } from '@angular/core';

import type { Resource } from '../../../core/data/resource';
import { Clock } from '../../../core/format/clock';
import { Viewport } from '../../../core/shell/viewport';
import { Icon } from '../../../shared/ui/icon/icon';
import { ShowMore } from '../../../shared/ui/lists/show-more';
import { MovesFocusOn } from '../../../shared/ui/surface';
import { lineMoment } from '../forms/dates';
import type { SpoolPageData } from '../forms/plan-words';
import { HistoryLine, lineWords, undoableEmptyWeightLine } from './history-words';
import type { HistoryAnswer } from './spool-data';

@Component({
  selector: 'app-spool-history',
  imports: [Icon, MovesFocusOn, ShowMore],
  host: { class: 'col g12' },
  template: `
    <div class="row g16 wrap justify-between">
      <h2 class="t2">What went on and off</h2>

      @if (canCorrect()) {
        <button type="button" class="btn sm" (click)="correct.emit()">
          <app-icon name="edit" />
          Correct the amount
        </button>
      }
    </div>

    @if (history().data(); as answer) {
      @if (answer.items.length === 0) {
        <p class="s m">No changes recorded yet.</p>
      } @else if (viewport.isPhone()) {
        <ul class="panel px-4">
          @for (row of rows(); track row.line.id) {
            <li
              class="row g12 border-line py-3 not-first:border-t"
              tabindex="-1"
              [attr.data-line]="lineName($index)"
            >
              <span class="grow min-w-0">
                <b class="block wrap-anywhere">{{ row.words.what }}</b>

                @for (text of row.words.under; track $index) {
                  <span class="s m block">{{ text }}</span>
                }

                <span class="s m block">{{ row.when }}. {{ row.words.how }}</span>

                @if (row.undoEventId; as eventId) {
                  <button type="button" class="link min-h-6" (click)="undo.emit(eventId)">
                    Undo the change
                  </button>
                }
              </span>

              <span class="flex-none text-right">
                <span class="block">{{ row.words.left }}</span>

                <span class="s m block">{{ row.words.change }}</span>
              </span>
            </li>
          }
        </ul>
      } @else {
        <div class="overflow-x-auto">
          <table class="t panel">
            <thead>
              <tr>
                <th scope="col">When</th>

                <th scope="col">What happened</th>

                <th scope="col" class="text-right">Change</th>

                <th scope="col" class="text-right">Left</th>

                <th scope="col">How we know</th>
              </tr>
            </thead>

            <tbody>
              @for (row of rows(); track row.line.id) {
                <tr tabindex="-1" [attr.data-line]="lineName($index)">
                  <td class="whitespace-nowrap">{{ row.when }}</td>

                  <th scope="row">
                    <span class="block wrap-anywhere">{{ row.words.what }}</span>

                    @for (text of row.words.under; track $index) {
                      <span class="s m block font-normal">{{ text }}</span>
                    }

                    @if (row.undoEventId; as eventId) {
                      <button
                        type="button"
                        class="link min-h-6 font-normal"
                        (click)="undo.emit(eventId)"
                      >
                        Undo the change
                      </button>
                    }
                  </th>

                  <td class="text-right">{{ row.words.change }}</td>

                  <td class="text-right">{{ row.words.left }}</td>

                  <td>
                    <span class="st" [class.ok]="row.words.isMeasured">
                      @if (row.words.isMeasured) {
                        <app-icon name="check" />
                      }

                      {{ row.words.how }}
                    </span>
                  </td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      }

      @if (answer.total === 1) {
        <p class="s m">Prints show up here when you confirm them.</p>
      }

      <!-- The button goes with the last lines: the focus moves to the first new one. -->
      <app-show-more
        noun="lines"
        [appMovesFocusOn]="'[data-line=' + lineName(answer.items.length) + ']'"
        [shown]="answer.items.length"
        [total]="answer.total"
        [busy]="history().busy()"
        [failed]="history().refreshFailed()"
        (more)="showMore.emit()"
      />
    } @else if (history().problem()) {
      <p class="row g12" role="alert">
        This part didn’t load

        <button type="button" class="btn sm" appMovesFocusOn (click)="history().reload()">
          Try again
        </button>
      </p>
    } @else {
      <p class="s m" role="status">Loading</p>
    }
  `,
})
export class SpoolHistory {
  private readonly clock = inject(Clock);

  protected readonly viewport = inject(Viewport);

  readonly history = input.required<Resource<HistoryAnswer>>();

  readonly holds = input.required<SpoolPageData['holds']>();

  readonly canCorrect = input.required<boolean>();

  readonly undo = output<string>();

  readonly correct = output<void>();

  readonly showMore = output<void>();

  protected readonly rows = computed(() => {
    const now = this.clock.now();
    const lines: readonly HistoryLine[] = this.history().data()?.items ?? [];

    const undoable = undoableEmptyWeightLine(lines);

    return lines.map((line) => ({
      line,
      undoEventId: line.id === undoable ? line.undo_event_id : null,
      when: lineMoment(line.happened_at, now),
      words: lineWords(line, this.holds(), lines),
    }));
  });

  /** Names a line, for the focus after "Show more". */
  protected lineName(index: number): string {
    return `line-${index}`;
  }
}
