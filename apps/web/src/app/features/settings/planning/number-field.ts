import { Component, ElementRef, booleanAttribute, input, model, viewChild } from '@angular/core';
import { FormValueControl, transformedValue } from '@angular/forms/signals';

import { FieldBase, typedMistake } from '../../../shared/ui/forms/fields/field-base';
import { FieldFrame } from '../../../shared/ui/forms/fields/field-frame';

/** A typed number with its unit inside the box, checked when you leave it (F17.5). */
@Component({
  selector: 'app-number-field',
  imports: [FieldFrame],
  template: `
    <app-field-frame
      [fieldId]="id"
      [label]="label()"
      [hideLabel]="true"
      [error]="shownError()"
      [text]="unavailableReason() ?? ''"
    >
      <div class="input w-28 gap-2" [class]="boxClass()">
        <input
          #control
          type="text"
          inputmode="decimal"
          autocomplete="off"
          [id]="id"
          [value]="typed()"
          [readOnly]="isLocked()"
          [attr.aria-disabled]="isLocked() || null"
          [attr.aria-invalid]="shownError() ? true : null"
          [attr.aria-describedby]="describedBy()"
          (input)="typed.set(control.value)"
          (blur)="leave()"
        />

        <span class="m">{{ unit() }}</span>
      </div>
    </app-field-frame>
  `,
})
export class NumberField extends FieldBase implements FormValueControl<number | null> {
  readonly value = model<number | null>(null);

  readonly unit = input.required<string>();

  /** The unit in a message, when it differs: "minutes". */
  readonly unitName = input('');

  readonly least = input.required<number>();

  readonly most = input.required<number>();

  /** One decimal is allowed; else whole numbers only. */
  readonly decimal = input(false, { transform: booleanAttribute });

  protected readonly typed = transformedValue<number | null, string>(this.value, {
    parse: (text) => {
      const trimmed = text.trim().replace(',', '.');
      const pattern = this.decimal() ? /^\d+(\.\d)?$/ : /^\d+$/;
      const value = pattern.test(trimmed) ? Number(trimmed) : null;
      const isAllowed = value !== null && value >= this.least() && value <= this.most();

      return isAllowed ? { value } : { value, error: typedMistake(this.problem(), text) };
    },
    format: (value) => (value === null ? '' : String(value)),
  });

  private readonly control = viewChild.required<ElementRef<HTMLInputElement>>('control');

  focus(options?: FocusOptions): void {
    this.control().nativeElement.focus(options);
  }

  protected override typedErrors() {
    return this.typed.parseErrors();
  }

  private problem(): string {
    const unit = this.unitName() || this.unit();

    return `Use ${this.least()} to ${this.most()} ${unit}.`;
  }
}
