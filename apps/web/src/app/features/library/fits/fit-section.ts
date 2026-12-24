/** "Can't tell for 7 more" and "Doesn't fit, 4": five rows, then all. */
import { Component, computed, input, output, signal } from '@angular/core';

import type { FitRow } from './fit-results';
import { FitRowView } from './fit-row';

const SHOWN_AT_FIRST = 5;

@Component({
  selector: 'app-fit-section',
  imports: [FitRowView],
  host: { class: 'block min-w-0' },
  template: `
    <section>
      <h2 class="t2">{{ heading() }}</h2>

      <p class="m">{{ line() }}</p>

      <ul>
        @for (row of shown(); track row.model.id) {
          <li class="border-line [&+li]:border-t">
            <app-fit-row
              [row]="row"
              [listedIds]="listedIds()"
              [isChecking]="isChecking()"
              (checkAgain)="checkAgain.emit()"
            />
          </li>
        }
      </ul>

      @if (shown().length < rows().length) {
        <button type="button" class="btn sm quiet mt-2" (click)="showsAll.set(true)">
          Show all {{ rows().length }}
        </button>
      }
    </section>
  `,
})
export class FitSection {
  readonly heading = input.required<string>();

  /** Under the heading. */
  readonly line = input.required<string>();

  readonly rows = input.required<readonly FitRow[]>();

  readonly listedIds = input<readonly string[]>([]);

  readonly isChecking = input(false);

  readonly checkAgain = output<void>();

  protected readonly showsAll = signal(false);

  protected readonly shown = computed(() =>
    this.showsAll() ? this.rows() : this.rows().slice(0, SHOWN_AT_FIRST),
  );
}
