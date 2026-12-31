import { _IdGenerator } from '@angular/cdk/a11y';
import { Component, WritableSignal, inject, input, output } from '@angular/core';

import { Icon } from '../../icon/icon';
import type { IconName } from '../../icon/icons';

/**
 * The field on top of the sheet that a date or time field opens on a phone (P6.13). The sheet
 * opens with the focus on the chosen day or time, so the keyboard only comes after a tap here.
 */
@Component({
  selector: 'app-sheet-field',
  imports: [Icon],
  host: { class: 'field mb-3 block' },
  template: `
    <label [attr.for]="id">{{ label() }}</label>

    <div class="input gap-2">
      <input
        #control
        type="text"
        autocomplete="off"
        [id]="id"
        [value]="fieldText()()"
        (input)="fieldText().set(control.value)"
        (keydown.enter)="done.emit()"
      />

      <app-icon [name]="icon()" />
    </div>
  `,
})
export class SheetField {
  readonly label = input.required<string>();

  readonly icon = input<IconName>('clock');

  protected readonly id = inject(_IdGenerator).getId('sheet-field-');

  /** The text of the field itself, so that what is typed here is typed there. */
  readonly fieldText = input.required<WritableSignal<string>>();

  readonly done = output<void>();
}
