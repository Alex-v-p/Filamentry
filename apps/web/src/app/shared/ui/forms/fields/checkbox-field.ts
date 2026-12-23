import { Component, ElementRef, model, viewChild } from '@angular/core';
import { FormCheckboxControl } from '@angular/forms/signals';

import { FieldBase } from './field-base';
import { ErrorText } from './field-frame';

/** One tick box with its words (P1). */
@Component({
  selector: 'app-checkbox-field',
  imports: [ErrorText],
  host: { class: 'block' },
  template: `
    <label class="check" [class.text-ink-2]="isLocked()">
      <input
        #control
        type="checkbox"
        [id]="id"
        [checked]="checked()"
        [attr.aria-disabled]="isLocked() || null"
        [attr.aria-invalid]="shownError() ? true : null"
        [attr.aria-describedby]="describedBy()"
        (click)="keepWhenLocked($event)"
        (change)="checked.set(control.checked)"
        (blur)="leave()"
      />

      <span>{{ label() }}</span>
    </label>

    @if (shownError()) {
      <app-error-text class="mt-1.5" [id]="textId">{{ shownError() }}</app-error-text>
    } @else if (text()) {
      <span class="s m mt-1.5 block" [id]="textId">{{ text() }}</span>
    }
  `,
  styleUrl: './choice-fields.css',
})
export class CheckboxField extends FieldBase implements FormCheckboxControl {
  readonly checked = model(false);

  private readonly control = viewChild.required<ElementRef<HTMLInputElement>>('control');

  focus(options?: FocusOptions): void {
    this.control().nativeElement.focus(options);
  }

  protected keepWhenLocked(event: Event): void {
    if (this.isLocked()) {
      event.preventDefault();
    }
  }
}
