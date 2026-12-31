import { Component, input } from '@angular/core';

import { Shortage, gramsText, plateName, spoolName } from './words';

/** "Plate by plate" on every spool that falls short (boards A19, K16, K18). */
@Component({
  selector: 'app-shortage-list',
  host: { class: 'col g12 empty:hidden' },
  template: `
    @for (shortage of shortages(); track shortage.spool.spool_id) {
      <section class="panel col g4 p-4">
        <h2 class="t3">
          {{ name(shortage) }}{{ shortage.at_least ? ' is at least ' : ' is '
          }}{{ grams(shortage.short_g) }}
          short
        </h2>

        <p class="s m">
          {{ grams(shortage.needed_g) }} needed, {{ grams(shortage.available_g) }} there
        </p>

        <ul class="s">
          @for (plate of shortage.plates; track plate.run_id) {
            <li>{{ plateText(plate) }}</li>
          }
        </ul>
      </section>
    }
  `,
})
export class ShortageList {
  readonly shortages = input.required<readonly Shortage[]>();

  protected readonly grams = gramsText;

  protected readonly plateText = plateName;

  protected name(shortage: Shortage): string {
    return spoolName(shortage.spool);
  }
}
