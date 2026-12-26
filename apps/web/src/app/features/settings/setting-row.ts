import { Component, booleanAttribute, input } from '@angular/core';

/** One setting: what it is on the left, its control on the right, a line between the rows. */
@Component({
  selector: 'app-setting-row',
  host: { class: 'block border-t border-line py-4' },
  template: `
    <div [class]="stacks() ? 'col g12 sm:flex-row sm:items-center sm:gap-6' : 'row g24'">
      <div class="grow">
        <p class="b">{{ title() }}</p>

        @if (text()) {
          <p class="s m max-w-130">{{ text() }}</p>
        }
      </div>

      <ng-content />
    </div>
  `,
})
export class SettingRow {
  readonly title = input.required<string>();

  readonly text = input('');

  /** A wide control goes below the text on a phone. */
  readonly stacks = input(false, { transform: booleanAttribute });
}
