import { Component, input, output } from '@angular/core';

import { CountWords } from '../numbers/amounts';
import { Icon } from '../icon/icon';

/** New items wait behind a button, so that the list doesn't move under the pointer. */
@Component({
  selector: 'app-show-new',
  imports: [Icon],
  host: { class: 'block', role: 'status' },
  template: `
    @if (count() > 0) {
      <button type="button" class="btn sm" (click)="show.emit()">
        <app-icon name="plus" />

        Show {{ count() }} new {{ count() === 1 ? words().one : words().many }}
      </button>
    }
  `,
})
export class ShowNew {
  readonly count = input.required<number>();

  readonly words = input.required<CountWords>();

  readonly show = output<void>();
}
