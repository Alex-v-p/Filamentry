/** The rows of the history, on the model page and on the history page. */
import { Component, computed, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { formatWhen, formatGramsAmount } from '../../../shared/ui/numbers';
import { modelLinks } from '../data/model-links';
import { HistoryRow, filamentOf, resultWords } from './history-values';

@Component({
  selector: 'app-history-list',
  imports: [RouterLink],
  template: `
    <ul class="col">
      @for (line of lines(); track $index) {
        <li class="border-b border-line py-2">
          @if (line.link) {
            <a class="link" [routerLink]="line.link">{{ line.date }}</a>
          } @else {
            <span>{{ line.date }}</span>
          }

          <p class="s">{{ line.facts }}</p>

          @if (line.note) {
            <p class="s m [overflow-wrap:anywhere]">{{ line.note }}</p>
          }
        </li>
      }
    </ul>
  `,
})
export class HistoryList {
  readonly modelId = input.required<string>();

  readonly rows = input.required<readonly HistoryRow[]>();

  protected readonly lines = computed(() => {
    const now = Date.now();

    return this.rows().map(({ print, revisionLabel }) => {
      const grams = formatGramsAmount(print.grams, 'used');
      const facts = [
        revisionLabel ? `Revision ${revisionLabel}` : 'Revision unknown',
        resultWords(print),
        filamentOf(print) ?? 'filament unknown',
        grams ?? 'grams unknown',
      ];

      return {
        date: formatWhen(print.finished_at, now)?.text ?? 'Date unknown',
        facts: facts.join(', '),
        note: print.notes,
        link: print.attempt_id ? modelLinks.print(this.modelId(), print.attempt_id) : null,
      };
    });
  });
}
