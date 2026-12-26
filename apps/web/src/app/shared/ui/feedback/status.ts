import { Component, booleanAttribute, input } from '@angular/core';

import { Icon } from '../icon/icon';
import { IconName } from '../icon/icons';

export type StatusKind = 'ok' | 'warn' | 'bad' | 'none';

/** The state of one item. Always an icon and words, so that colour never carries it alone. */
@Component({
  selector: 'app-status',
  imports: [Icon],
  template: `
    <span class="st" [class]="kind()" [class.pill]="pill()">
      <app-icon [name]="icon()" />

      {{ words() }}
    </span>
  `,
})
export class Status {
  readonly kind = input.required<StatusKind>();

  readonly icon = input.required<IconName>();

  readonly words = input.required<string>();

  /** The boxed form, on tiles and titles. In a row of a list there is no box. */
  readonly pill = input(false, { transform: booleanAttribute });
}
