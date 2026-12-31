import { Component, input } from '@angular/core';

/** One numbered cell of a design board. */
@Component({
  selector: 'app-pattern-cell',
  host: { class: 'col g12 min-w-0' },
  template: `
    <div>
      <h3 class="t3">{{ heading() }}</h3>

      <p class="s m">{{ explains() }}</p>
    </div>

    <div class="min-w-0">
      <ng-content />
    </div>
  `,
})
export class PatternCell {
  readonly heading = input.required<string>();

  readonly explains = input('');
}
