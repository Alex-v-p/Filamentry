import { Component, afterNextRender, viewChild } from '@angular/core';

import { DateRules } from '../values/date-text';
import { LocalDay } from '../values/local-time';
import { Calendar } from './calendar';
import { injectSurfaceData } from './form-surfaces';

export interface DateCalendarData {
  rules: DateRules;
  selected: LocalDay | null;
  choose: (day: LocalDay) => void;

  /** The field takes over what is typed while its calendar is open. */
  typeInstead: (key: string) => void;
}

/** The calendar under a date field (P6.1). Content of a `popover` surface. */
@Component({
  selector: 'app-date-calendar',
  imports: [Calendar],
  template: `
    <app-calendar
      [rules]="data.rules"
      [selected]="data.selected"
      (picked)="data.choose($event)"
      (keydown)="onKey($event)"
    />
  `,
})
export class DateCalendar {
  protected readonly data = injectSurfaceData<DateCalendarData>();

  private readonly calendar = viewChild.required(Calendar);

  constructor() {
    afterNextRender(() => this.calendar().focusCurrent());
  }

  protected onKey(event: KeyboardEvent): void {
    const isErasing = event.key === 'Backspace' || event.key === 'Delete';
    const isText = event.key.length === 1 && event.key !== ' ';
    const isShortcut = event.ctrlKey || event.metaKey || event.altKey;

    if (isShortcut || !(isErasing || isText)) {
      return;
    }

    event.preventDefault();
    this.data.typeInstead(isErasing ? '' : event.key);
  }
}
