/** Which spools get a label (H10). */
import { Component, input, output } from '@angular/core';

import { SpoolLabel, listLine } from './label-data';

@Component({
  selector: 'app-label-choices',
  host: { class: 'col g12' },
  template: `
    <div class="row g8">
      <h2 class="t2 grow">Spools</h2>

      <button type="button" class="btn sm quiet" (click)="allSelected.emit()">Select all</button>
    </div>

    <ul class="panel px-5 py-1">
      @for (label of labels(); track label.id; let first = $first) {
        <li [class.border-t]="!first" [class.border-line]="!first">
          <label class="check py-2">
            <input
              type="checkbox"
              [checked]="chosen().has(label.id)"
              (change)="ticked.emit(label.id)"
            />

            <span class="min-w-0 grow wrap-anywhere">
              <span class="b block">{{ label.name }}</span>
              <span class="s m block">{{ line(label) }}</span>
            </span>

            <b>{{ label.code }}</b>
          </label>
        </li>
      }
    </ul>
  `,
})
export class LabelChoices {
  readonly labels = input.required<readonly SpoolLabel[]>();

  readonly chosen = input.required<ReadonlySet<string>>();

  readonly ticked = output<string>();

  readonly allSelected = output<void>();

  protected readonly line = listLine;
}
