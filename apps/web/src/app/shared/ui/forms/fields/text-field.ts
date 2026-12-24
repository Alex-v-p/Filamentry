import { Component, ElementRef, booleanAttribute, input, model, viewChild } from '@angular/core';
import { FormValueControl } from '@angular/forms/signals';

import { FieldBase } from './field-base';
import { FieldFrame } from './field-frame';

/** One line of text (P1, P7). */
@Component({
  selector: 'app-text-field',
  imports: [FieldFrame],
  template: `
    <app-field-frame
      [fieldId]="id"
      [label]="label()"
      [hideLabel]="hideLabel()"
      [optional]="optional()"
      [error]="shownError()"
      [text]="text()"
    >
      <div class="input gap-2" [class]="boxClass()">
        <input
          #control
          [id]="id"
          [type]="type()"
          [value]="value()"
          [readOnly]="isLocked()"
          [attr.autocomplete]="autocomplete()"
          [attr.inputmode]="inputmode()"
          [attr.spellcheck]="verbatim() ? 'false' : null"
          [attr.autocorrect]="verbatim() ? 'off' : null"
          [attr.autocapitalize]="verbatim() ? 'off' : null"
          [attr.aria-disabled]="isLocked() || null"
          [attr.aria-invalid]="shownError() ? true : null"
          [attr.aria-describedby]="describedBy()"
          (input)="value.set(control.value)"
          (blur)="onBlur()"
        />

        @if (busy()) {
          <span class="spin" role="status" aria-label="Loading"></span>
        }
      </div>
    </app-field-frame>
  `,
})
export class TextField extends FieldBase implements FormValueControl<string> {
  readonly value = model('');

  readonly type = input<'text' | 'password' | 'url'>('text');

  readonly autocomplete = input('off');

  readonly inputmode = input<string | null>(null);

  /** For codes, where every letter counts: the device doesn't check, correct or capitalise. */
  readonly verbatim = input(false, { transform: booleanAttribute });

  /** The value is being looked up, for example a name that must be free. */
  readonly busy = input(false, { transform: booleanAttribute });

  private readonly control = viewChild.required<ElementRef<HTMLInputElement>>('control');

  focus(options?: FocusOptions): void {
    this.control().nativeElement.focus(options);
  }

  protected onBlur(): void {
    // Spaces are part of a password.
    if (this.type() !== 'password' && !this.isLocked()) {
      this.value.set(this.value().trim());
    }

    this.leave();
  }
}
