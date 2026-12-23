import { Component, WritableSignal, input, output } from '@angular/core';

/**
 * The field on top of the sheet that a date or time field opens on a phone (P6.13). The sheet
 * opens with the focus on the chosen day or time, so the keyboard only comes after a tap here.
 */
@Component({
  selector: 'app-sheet-field',
  host: { class: 'mb-3 block' },
  template: `
    <input
      #control
      type="text"
      class="input"
      autocomplete="off"
      [attr.aria-label]="label()"
      [value]="fieldText()()"
      (input)="fieldText().set(control.value)"
      (keydown.enter)="done.emit()"
    />
  `,
})
export class SheetField {
  readonly label = input.required<string>();

  /** The text of the field itself, so that what is typed here is typed there. */
  readonly fieldText = input.required<WritableSignal<string>>();

  readonly done = output<void>();
}
