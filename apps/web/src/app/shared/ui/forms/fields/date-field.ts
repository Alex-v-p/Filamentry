import { Component, booleanAttribute, computed, input, model, untracked } from '@angular/core';
import { FormValueControl, transformedValue } from '@angular/forms/signals';

import { Icon } from '../../icon/icon';
import { DateCalendar, DateCalendarData } from '../pickers/date-calendar';
import { DateRules, dayProblem, dayText, parseDay, shortDayText } from '../values/date-text';
import { LocalDay } from '../values/local-time';
import { parsedValue } from '../values/parsed';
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
          [attr.inputmode]="isPhone() ? 'none' : null"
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

  /** Leaves out the year where the field is narrow and the day is clear without it (P6.4). */
  readonly short = input(false, { transform: booleanAttribute });

  private readonly now = injectLocalNow();

  private readonly rules = computed<DateRules>(() => ({
    today: this.now().day,
    earliest: this.earliest(),
    latest: this.latest(),
  }));

  protected readonly typed = transformedValue<LocalDay | null, string>(this.value, {
    parse: (text) => {
      const current = this.value();

      // The field's own text stands for the day it was written from, also without its year.
      const isOwnText = current !== null && text === this.write(current);
      const { value, problem } = isOwnText ? parsedValue(current) : parseDay(text, this.rules());

      if (problem !== null) {
        return { value: null, error: typedMistake(problem, text) };
      }

      const notAllowed = value === null ? null : dayProblem(value, this.rules());

      return notAllowed === null ? { value } : { value, error: typedMistake(notAllowed, text) };
    },
    format: (value) => this.write(value),
  });

  protected override typedErrors() {
    return this.typed.parseErrors();
  }

  protected async showPicker(): Promise<void> {
    const day = await this.picker.open((surfaces) =>
      surfaces.open<DateCalendar, DateCalendarData, LocalDay>(DateCalendar, {
        kind: 'popover',
        belongsToField: true,
        title: this.label(),
        origin: this.box().nativeElement,
        data: {
          rules: this.rules(),
          selected: this.value(),
          fieldText: this.typed,
          typeInstead: (typed) => this.typeInstead(typed),
        },
      }),
    );

    if (day !== undefined) {
      this.value.set(day);
      this.typed.set(this.write(day));
    }
  }

  protected tidy(): void {
    const normalText = this.write(this.value());

    if (this.value() !== null && this.typed() !== normalText) {
      this.typed.set(normalText);
    }
  }

  private write(value: LocalDay | null): string {
    // Not tracked: a new day must not write over what is being typed.
    const rules = untracked(this.rules);

    return this.short() ? shortDayText(value, rules) : dayText(value);
  }
}
