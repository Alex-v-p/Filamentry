import { Component, input, model } from '@angular/core';

import { Chip } from '../button/chip';
import { Icon } from '../icon/icon';
import { IconName } from '../icon/icons';

/** A yes/no filter: filled when on, and it applies at once. */
@Component({
  selector: 'app-toggle-chip',
  imports: [Chip, Icon],
  host: { class: 'inline-flex' },
  template: `
    <button appChip [on]="on()" (click)="on.set(!on())">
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
