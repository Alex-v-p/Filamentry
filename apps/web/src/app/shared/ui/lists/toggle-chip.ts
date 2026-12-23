import { Component, input, model } from '@angular/core';

import { Icon } from '../icon/icon';
import { IconName } from '../icon/icons';

/** A yes/no filter: filled when on, and it applies at once. */
@Component({
  selector: 'app-toggle-chip',
  imports: [Icon],
  host: { class: 'inline-flex' },
  template: `
    <button type="button" class="chip" [attr.aria-pressed]="on()" (click)="on.set(!on())">
      @if (icon(); as name) {
        <app-icon [name]="name" [size]="15" />
      }

      {{ label() }}
    </button>
  `,
})
export class ToggleChip {
  readonly label = input.required<string>();

  readonly icon = input<IconName>();

  readonly on = model(false);
}
