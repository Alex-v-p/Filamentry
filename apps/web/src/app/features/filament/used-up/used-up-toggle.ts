/** "Show 3 used up spools" under the list, at both sizes (H38, H39). */
import { Component, input, output } from '@angular/core';

import { Icon } from '../../../shared/ui/icon/icon';

@Component({
  selector: 'app-used-up-toggle',
  imports: [Icon],
  host: { class: 'block' },
  template: `
    <button
      type="button"
      class="btn quiet"
      [attr.aria-expanded]="isShown()"
      (click)="toggled.emit()"
    >
      <app-icon [name]="isShown() ? 'minus' : 'down'" />

      {{ isShown() ? 'Hide' : 'Show' }} {{ count() }} used up
      {{ count() === 1 ? 'spool' : 'spools' }}
    </button>
  `,
})
export class UsedUpToggle {
  readonly count = input.required<number>();

  readonly isShown = input.required<boolean>();

  readonly toggled = output<void>();
}
