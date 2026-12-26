import { Component, computed, input } from '@angular/core';

import { Icon } from '../icon/icon';
import { IconName } from '../icon/icons';

export type NoteKind = 'info' | 'warn' | 'bad' | 'ok';

const ICON_BY_KIND: Record<NoteKind, IconName> = {
  info: 'info',
  warn: 'warn',
  bad: 'warn',
  ok: 'check',
};

/**
 * A message in the page, above what it is about. It stays as long as it is true. A button for it
 * is projected with the attribute `noteAction`.
 */
@Component({
  selector: 'app-note',
  imports: [Icon],
  host: { class: 'block' },
  template: `
    <div
      class="note"
      [class.warn]="kind() === 'warn'"
      [class.bad]="kind() === 'bad'"
      [class.ok]="kind() === 'ok'"
      [attr.role]="quiet() ? null : kind() === 'bad' ? 'alert' : 'status'"
    >
      <app-icon [name]="shownIcon()" />

      <div class="grow">
        <p class="b">{{ heading() }}</p>

        @if (body()) {
          <p class="s">{{ body() }}</p>
        }
      </div>

      <div class="flex-none empty:hidden">
        <ng-content select="[noteAction]" />
      </div>
    </div>
  `,
})
export class Note {
  readonly kind = input<NoteKind>('info');

  readonly icon = input<IconName>();

  readonly heading = input.required<string>();

  readonly body = input<string>();

  /** Not read out when it appears or changes, as when its text counts down. */
  readonly quiet = input(false);

  protected readonly shownIcon = computed(() => this.icon() ?? ICON_BY_KIND[this.kind()]);
}
