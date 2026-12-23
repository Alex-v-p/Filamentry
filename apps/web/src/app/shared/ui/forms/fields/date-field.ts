import { Component, booleanAttribute, computed, input, model, untracked } from '@angular/core';
import { FormValueControl, transformedValue } from '@angular/forms/signals';

import { Icon } from '../../icon/icon';
import { DateCalendar, DateCalendarData } from '../pickers/date-calendar';
import { DateRules, dayProblem, dayText, parseDay } from '../values/date-text';
import { LocalDay } from '../values/local-time';
import { typedMistake } from './field-base';
import { FieldFrame } from './field-frame';
import { injectLocalNow } from './local-now';
import { TypedPickerBase } from './typed-picker-base';

/** A calendar day as `YYYY-MM-DD` in the owner's time zone (P6.1). */
@Component({
  selector: 'app-date-field',
  imports: [FieldFrame, Icon],
  template: `
    <app-field-frame
      [fieldId]="id"
      [label]="label()"
      [hideLabel]="hideLabel()"
      [optional]="optional()"
      [error]="shownError()"
      [text]="text()"
    >
      <div
        #box
        class="input gap-2"
        tabindex="-1"
        [class]="boxClass()"
        (click)="open()"
        (focus)="focus()"
      >
        <app-icon name="plan" />

        <input
          #control
          type="text"
          role="combobox"
          aria-haspopup="dialog"
          autocomplete="off"
          [id]="id"
          [value]="typed()"
          [readOnly]="isLocked()"
          [attr.aria-expanded]="picker.isOpen()"
          [attr.aria-disabled]="isLocked() || null"
          [attr.aria-invalid]="shownError() ? true : null"
          [attr.aria-describedby]="describedBy()"
          (input)="typed.set(control.value)"
          (keydown.arrowdown)="open($event)"
          (blur)="onBlur()"
        />

        <app-icon name="down" />
      </div>
    </app-field-frame>
  `,
})
export class DateField extends TypedPickerBase implements FormValueControl<LocalDay | null> {
  readonly value = model<LocalDay | null>(null);

  /** First and last day that can be chosen, `YYYY-MM-DD`. */
  readonly earliest = input<LocalDay | null>(null);

  readonly latest = input<LocalDay | null>(null);

  /** Leaves out this year where the field is narrow (P6.4). */
  readonly short = input(false, { transform: booleanAttribute });

  private readonly now = injectLocalNow();

  private readonly rules = computed<DateRules>(() => ({
    today: this.now().day,
    earliest: this.earliest(),
    latest: this.latest(),
  }));

  protected readonly typed = transformedValue<LocalDay | null, string>(this.value, {
    parse: (text) => {
      const { value, problem } = parseDay(text, this.rules());

      if (problem !== null) {
        return { value: null, error: typedMistake(problem) };
      }

      const notAllowed = value === null ? null : dayProblem(value, this.rules());

      return notAllowed === null ? { value } : { value, error: typedMistake(notAllowed) };
    },
    format: (value) => this.write(value),
  });

  protected override typedErrors() {
    return this.typed.parseErrors();
  }

  protected showPicker(): void {
    const data: DateCalendarData = {
      rules: this.rules(),
      selected: this.value(),
      choose: (day) => {
        this.typed.set(this.write(day));
        void this.picker.close();
      },
      typeInstead: (key) => void this.typeInstead(key),
    };

    this.picker.open(DateCalendar, {
      kind: 'popover',
      title: this.label(),
      origin: this.box().nativeElement,
      data,
    });
  }

  protected tidy(): void {
    const normalText = this.write(this.value());

    if (this.value() !== null && this.typed() !== normalText) {
      this.typed.set(normalText);
    }
  }

  private write(value: LocalDay | null): string {
    // Not tracked: a new day must not write over what is being typed.
    const omitYearOf = this.short() ? untracked(this.now).day : undefined;

    return dayText(value, omitYearOf);
  }
}
