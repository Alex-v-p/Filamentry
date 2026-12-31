import { Component, ElementRef, model, viewChild } from '@angular/core';
import { FormValueControl, transformedValue } from '@angular/forms/signals';

import { DurationText, durationText, parseDuration } from '../values/duration-text';
import { FieldBase, typedMistake } from './field-base';
import { FieldFrame } from './field-frame';

/** A duration in whole seconds, typed as hours and minutes; both empty is Unknown (P6.7). */
@Component({
  selector: 'app-duration-field',
  imports: [FieldFrame],
  template: `
    <app-field-frame
      group
      [fieldId]="id"
      [label]="label()"
      [hideLabel]="hideLabel()"
      [optional]="optional()"
      [error]="shownError()"
      [text]="text()"
    >
      <div class="grid grid-cols-2 gap-3" (focusout)="onFocusOut($event)">
        <div class="input gap-2" [class]="boxClass()">
          <input
            #hours
            type="text"
            inputmode="numeric"
            autocomplete="off"
            aria-label="Hours"
            [value]="typed().hours"
            [readOnly]="isLocked()"
            [attr.aria-disabled]="isLocked() || null"
            [attr.aria-invalid]="shownError() ? true : null"
            [attr.aria-describedby]="describedBy()"
            (input)="typed.set({ hours: hours.value, minutes: typed().minutes })"
          />
          <span class="m">h</span>
        </div>

        <div class="input gap-2" [class]="boxClass()">
          <input
            #minutes
            type="text"
            inputmode="numeric"
            autocomplete="off"
            aria-label="Minutes"
            [value]="typed().minutes"
            [readOnly]="isLocked()"
            [attr.aria-disabled]="isLocked() || null"
            [attr.aria-invalid]="shownError() ? true : null"
            [attr.aria-describedby]="describedBy()"
            (input)="typed.set({ hours: typed().hours, minutes: minutes.value })"
            (blur)="tidy()"
          />
          <span class="m">min</span>
        </div>
      </div>
    </app-field-frame>
  `,
})
export class DurationField extends FieldBase implements FormValueControl<number | null> {
  readonly value = model<number | null>(null);

  protected readonly typed = transformedValue<number | null, DurationText>(this.value, {
    parse: (text) => {
      const { value, problem } = parseDuration(text);

      return problem === null
        ? { value }
        : { value: null, error: typedMistake(problem, text.hours, text.minutes) };
    },
    format: durationText,
  });

  private readonly hours = viewChild.required<ElementRef<HTMLInputElement>>('hours');

  focus(options?: FocusOptions): void {
    this.hours().nativeElement.focus(options);
  }

  protected override typedErrors() {
    return this.typed.parseErrors();
  }

  /** 90 minutes becomes 1 h 30 min. */
  protected tidy(): void {
    if (this.value() === null) {
      return;
    }

    const { hours, minutes } = durationText(this.value());
    const typed = this.typed();

    if (typed.hours !== hours || typed.minutes !== minutes) {
      this.typed.set({ hours, minutes });
    }
  }

  protected onFocusOut(event: FocusEvent): void {
    const both = event.currentTarget as HTMLElement;

    // From hours to minutes is not leaving yet: the minutes may still follow.
    if (!both.contains(event.relatedTarget as Node | null)) {
      this.tidy();
      this.leave();
    }
  }
}
