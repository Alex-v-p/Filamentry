/** The rows of the history, on the model page and on the history page. */
import { Component, computed, inject, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Button } from '../../../shared/ui/button/button';
import { Icon } from '../../../shared/ui/icon/icon';
import { DemoMark, formatGramsAmount, formatWhen } from '../../../shared/ui/numbers';
import { modelLinks } from '../data/model-links';
import { ModelStore } from '../data/model-store';
import { HistoryRow, filamentOf, resultWords, revisionText } from './history-values';
import { PrintActions } from './print-actions';

@Component({
  selector: 'app-history-list',
  imports: [Button, DemoMark, Icon, RouterLink],
  template: `
    <ul class="col">
      @for (line of lines(); track line.id) {
        <li class="flex items-start gap-2 border-b border-line py-2">
          <div class="min-w-0 grow">
            <div class="row g8 wrap">
              @if (line.link) {
                <a class="link" [routerLink]="line.link">{{ line.date }}</a>
              } @else {
                <span>{{ line.date }}</span>
              }

              <app-demo-mark [demo]="line.row.print.simulated" />
            </div>

            <p class="s">{{ line.facts }}</p>

            @if (line.note) {
              <p class="s m [overflow-wrap:anywhere]">{{ line.note }}</p>
            }
          </div>

          @if (line.link) {
            <button
              appButton
              icon
              aria-haspopup="menu"
              [attr.aria-label]="'More for the print, ' + line.date"
              (click)="openPrintMenu(line.row, $event.currentTarget)"
            >
              <app-icon name="more" />
            </button>
          }
        </li>
      }
    </ul>
  `,
})
export class HistoryList {
  readonly modelId = input.required<string>();

  readonly rows = input.required<readonly HistoryRow[]>();

  private readonly store = inject(ModelStore);

  private readonly actions = inject(PrintActions);

  protected readonly lines = computed(() => {
    const now = Date.now();
    const usage = new Map(
      (this.store.printerHistory.data() ?? []).flatMap((record) =>
        record.print ? [[record.print.attempt_id, record] as const] : [],
      ),
    );

    return this.rows().map((row, index) => {
      const { print } = row;
      const recorded = print.attempt_id ? usage.get(print.attempt_id) : undefined;
      const grams = formatGramsAmount(recorded ? recorded.used_g : print.grams, 'used');
      const used = grams && recorded?.used_is_minimum ? `At least ${grams}` : grams;
      const facts = [
        revisionText(row),
        resultWords(print),
        filamentOf(print) ?? 'filament unknown',
        used ?? 'grams unknown',
      ];

      return {
        // The same print keeps its row, and with it the focus, when the page is read again.
        id: print.attempt_id ?? `row-${index}`,
        row,
        date: formatWhen(print.finished_at, now)?.text ?? 'Date unknown',
        facts: facts.join(', '),
        note: print.notes,
        link: print.attempt_id ? modelLinks.print(this.modelId(), print.attempt_id) : null,
      };
    });
  });

  protected openPrintMenu(row: HistoryRow, origin: EventTarget | null): void {
    void this.actions.openMenu(this.store, row, origin as HTMLElement);
  }
}
