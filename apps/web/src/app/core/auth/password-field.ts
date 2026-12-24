import { Component, ElementRef, input, model, signal, viewChild } from '@angular/core';
import { FormValueControl } from '@angular/forms/signals';

import { FieldBase } from '../../shared/ui/forms/fields/field-base';
import { FieldFrame } from '../../shared/ui/forms/fields/field-frame';
import { Icon } from '../../shared/ui/icon/icon';

/**
 * A password with a button that shows it. Its `autocomplete` ends in "password" also while it shows
 * as text, so a form made with `createEditForm` treats it as secret by itself.
 */
@Component({
  selector: 'app-password-field',
  imports: [FieldFrame, Icon],
  template: `
    <app-field-frame [fieldId]="id" [label]="label()" [error]="shownError()" [text]="text()">
      <div class="input gap-2" [class]="boxClass()">
        <input
          #control
          [id]="id"
          [type]="isShown() ? 'text' : 'password'"
          [value]="value()"
          [readOnly]="isLocked()"
          [attr.autocomplete]="autocomplete()"
          autocapitalize="off"
          spellcheck="false"
          [attr.aria-disabled]="isLocked() || null"
          [attr.aria-invalid]="shownError() ? true : null"
          [attr.aria-describedby]="describedBy()"
          (input)="value.set(control.value)"
          (blur)="leave()"
        />

        <button
          type="button"
          class="btn quiet icon -mr-3.5 flex-none"
          [class.bg-selected]="isShown()"
          [attr.aria-label]="isShown() ? 'Hide password' : 'Show password'"
          [attr.aria-pressed]="isShown()"
          (click)="isShown.set(!isShown())"
        >
          <app-icon name="eye" />
        </button>
      </div>
    </app-field-frame>
  `,
})
export class PasswordField extends FieldBase implements FormValueControl<string> {
  readonly value = model('');

  readonly autocomplete = input<'current-password' | 'new-password'>('current-password');

  protected readonly isShown = signal(false);

  private readonly control = viewChild.required<ElementRef<HTMLInputElement>>('control');

  focus(options?: FocusOptions): void {
    this.control().nativeElement.focus(options);
  }

  /** For a wrong password: it stays, selected, so that typing replaces it. */
  select(): void {
    this.focus();
    this.control().nativeElement.select();
  }
}
