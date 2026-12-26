import { Component, ElementRef, booleanAttribute, input, model, viewChild } from '@angular/core';
import { FormValueControl, transformedValue } from '@angular/forms/signals';

import { gramsText, parseGrams } from '../values/grams-text';
import { FieldBase, typedMistake } from './field-base';
import { FieldFrame } from './field-frame';

/**
 * Grams as an exact decimal string ("1.50"), `null` while unknown. `big` is the weigh-in field.
 */
@Component({
  selector: 'app-grams-field',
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
      <div class="input gap-2" [class]="boxClass()" [class.big]="big()">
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

        <span class="m" [class]="big() ? 'text-t2 font-medium tracking-normal' : ''">g</span>
      </div>
    </app-field-frame>
  `,
})
export class GramsField extends FieldBase implements FormValueControl<string | null> {
  readonly value = model<string | null>(null);

  readonly big = input(false, { transform: booleanAttribute });

  protected readonly typed = transformedValue<string | null, string>(this.value, {
    parse: (text) => {
      const { value, problem } = parseGrams(text);

      return problem === null ? { value } : { value: null, error: typedMistake(problem, text) };
    },
    format: gramsText,
  });

  private readonly control = viewChild.required<ElementRef<HTMLInputElement>>('control');

  focus(options?: FocusOptions): void {
    this.control().nativeElement.focus(options);
  }

  protected override typedErrors() {
    return this.typed.parseErrors();
  }

  protected onBlur(): void {
    const isReadable = this.typed.parseErrors().length === 0;
    const normalText = gramsText(this.value());

    // Setting the text parses it again, so a value nobody touched is left alone.
    if (isReadable && this.typed() !== normalText) {
      this.typed.set(normalText);
    }

    this.leave();
  }
}
