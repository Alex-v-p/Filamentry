import { Component, booleanAttribute, input, model } from '@angular/core';
import { FormValueControl, transformedValue } from '@angular/forms/signals';

import { Icon } from '../../icon/icon';
import { PickList } from '../pickers/pick-list';
import { timeListData } from '../pickers/time-list';
import { LocalTime } from '../values/local-time';
import { parseTime } from '../values/time-text';
import { typedMistake } from './field-base';
import { FieldFrame } from './field-frame';
import { injectLocalNow } from './local-now';
import { LEAST_LIST_WIDTH } from './select-field';
import { TypedPickerBase } from './typed-picker-base';

/** A local time as `HH:MM`: typed per minute, listed per 15 (P6.3). */
@Component({
  selector: 'app-time-field',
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
        <input
          #control
          type="text"
          role="combobox"
          aria-haspopup="listbox"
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

        <app-icon name="clock" />
      </div>
    </app-field-frame>
  `,
})
export class TimeField extends TypedPickerBase implements FormValueControl<LocalTime | null> {
  readonly value = model<LocalTime | null>(null);

  /** An end may be 24:00. */
  readonly isEnd = input(false, { transform: booleanAttribute });

  private readonly now = injectLocalNow();

  protected readonly typed = transformedValue<LocalTime | null, string>(this.value, {
    parse: (text) => {
      const { value, problem } = parseTime(text, { isEnd: this.isEnd() });

      return problem === null ? { value } : { value: null, error: typedMistake(problem) };
    },
    format: (value) => value ?? '',
  });

  protected override typedErrors() {
    return this.typed.parseErrors();
  }

  protected showPicker(): void {
    const origin = this.box().nativeElement;

    this.picker.open(PickList<LocalTime>, {
      kind: 'list',
      title: this.label(),
      origin,
      width: Math.max(origin.offsetWidth, LEAST_LIST_WIDTH),
      data: timeListData({
        label: this.label(),
        selected: this.value(),
        now: this.now().time,
        isEnd: this.isEnd(),
        choose: (time) => {
          this.typed.set(time);
          void this.picker.close();
        },
        typeInstead: (key) => void this.typeInstead(key),
        leave: () => this.leavePicker(),
      }),
    });
  }

  protected tidy(): void {
    const value = this.value();

    if (value !== null && this.typed() !== value) {
      this.typed.set(value);
    }
  }
}
