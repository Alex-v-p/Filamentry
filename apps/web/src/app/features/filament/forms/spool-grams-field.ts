import { Component, ElementRef, model, viewChild } from '@angular/core';
import { FormValueControl, transformedValue } from '@angular/forms/signals';

import { fromThousandths, toThousandths } from '../../../core/format/decimal';
import { FieldBase, typedMistake } from '../../../shared/ui/forms/fields/field-base';
import { FieldFrame } from '../../../shared/ui/forms/fields/field-frame';
import { gramsText } from '../../../shared/ui/forms/values/grams-text';
import { readGrams } from '../weigh/grams-entry';

/** D4 uses a decimal point even in "1.234". Parse the literal before any grouping. */
@Component({
  selector: 'app-spool-grams-field',
  imports: [FieldFrame],
  template: `
    <app-field-frame
      [fieldId]="id"
      [label]="label()"
      [optional]="optional()"
      [error]="shownError()"
      [text]="text()"
    >
      <div class="input gap-2" [class]="boxClass()">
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
          (blur)="onBlur()"
        />
        <span class="m">g</span>
      </div>
    </app-field-frame>
  `,
})
export class SpoolGramsField extends FieldBase implements FormValueControl<string | null> {
  readonly value = model<string | null>(null);
  private readonly control = viewChild.required<ElementRef<HTMLInputElement>>('control');

  protected readonly typed = transformedValue<string | null, string>(this.value, {
    parse: (text) => {
      // The form applies the narrower limits for a scale reading or an empty spool.
      const { value, problem } = readGrams(text, {
        maximum: 10000,
        emptyMessage: '',
        tooMuchMessage: 'Enter at most 10,000 g.',
      });
      if (problem) {
        return { value: null, error: typedMistake(problem, text) };
      }
      return { value: value === null ? null : fromThousandths(toThousandths(value)!, 2) };
    },
    format: gramsText,
  });

  protected override typedErrors() {
    return this.typed.parseErrors();
  }

  protected onBlur(): void {
    const formatted = gramsText(this.value());
    if (!this.typedErrors().length && this.typed() !== formatted) {
      this.typed.set(formatted);
    }
    this.leave();
  }

  focus(options?: FocusOptions): void {
    this.control().nativeElement.focus(options);
  }
}
