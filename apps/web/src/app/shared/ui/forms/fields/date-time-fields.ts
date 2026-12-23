import { Component, input } from '@angular/core';
import { FieldTree, FormField, SchemaPath, SchemaPathTree, validate } from '@angular/forms/signals';

import { Button } from '../../button/button';
import { LocalDay, LocalMoment, LocalTime, missingTimeProblem } from '../values/local-time';
import { DateField } from './date-field';
import { injectLocalNow } from './local-now';
import { TimeField } from './time-field';

export interface DayAndTime {
  day: LocalDay | null;
  time: LocalTime | null;
}

/** Refuses a time that the clock skips on that day, such as 02:30 on Sun 29 March 2026. */
export function existingTimeRule(
  day: SchemaPath<LocalDay | null>,
  time: SchemaPath<LocalTime | null>,
): void {
  validate(time, ({ value, valueOf }) => {
    const chosenDay = valueOf(day);
    const chosenTime = value();
    const message = chosenDay && chosenTime ? missingTimeProblem(chosenDay, chosenTime) : null;

    return message ? { kind: 'missing-time', message } : null;
  });
}

/** The rules of a day and time that belong together. */
export function dayAndTimeRules(path: SchemaPathTree<DayAndTime>): void {
  existingTimeRule(path.day, path.time);
}

/** A day and a time next to each other, with "Now" (P6.4). */
@Component({
  selector: 'app-date-time-fields',
  imports: [Button, DateField, FormField, TimeField],
  template: `
    <div class="flex flex-col gap-2">
      <div class="grid grid-cols-[repeat(auto-fit,minmax(150px,1fr))] gap-3">
        <app-date-field
          label="Day"
          short
          [formField]="field().day"
          [earliest]="earliest()"
          [latest]="latest()"
        />

        <app-time-field label="Time" [formField]="field().time" />
      </div>

      <div>
        <button appButton small (click)="useNow()">Now</button>
      </div>
    </div>
  `,
})
export class DateTimeFields {
  readonly field = input.required<FieldTree<DayAndTime>>();

  readonly earliest = input<LocalDay | null>(null);

  readonly latest = input<LocalDay | null>(null);

  private readonly now = injectLocalNow();

  protected useNow(): void {
    const moment: LocalMoment = this.now();

    // Also clears what was typed and couldn't be read.
    this.field().day().reset();
    this.field().time().reset();
    this.field()().value.set(moment);
  }
}
