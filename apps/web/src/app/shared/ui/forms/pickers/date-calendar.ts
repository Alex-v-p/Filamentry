import { Component, WritableSignal } from '@angular/core';

import { SurfaceFrame, injectSurface } from '../../surface';
import { DateRules } from '../values/date-text';
import { LocalDay } from '../values/local-time';
import { Calendar } from './calendar';
import { SheetField } from './sheet-field';

export interface DateCalendarData {
  rules: DateRules;
  selected: LocalDay | null;

  /** The text of the field, to type in on top of the sheet on a phone. */
  fieldText?: WritableSignal<string>;

  /** The field takes over what is typed while its calendar is open. */
  typeInstead: (key: string) => void;
}

/** The calendar under a date field (P6.1). Content of a `popover` surface; closes with the day. */
@Component({
  selector: 'app-date-calendar',
  imports: [Calendar, SheetField, SurfaceFrame],
  template: `
    <app-surface-frame hidesTitle>
      @if (surface.form() === 'sheet' && surface.data.fieldText; as fieldText) {
        <app-sheet-field
          icon="plan"
          [label]="surface.title"
          [fieldText]="fieldText"
          (done)="surface.close()"
        />
      }

      <app-calendar
        [rules]="surface.data.rules"
        [selected]="surface.data.selected"
        (picked)="surface.close($event)"
        (keydown)="onKey($event)"
      />
    </app-surface-frame>
  `,
})
export class DateCalendar {
  protected readonly surface = injectSurface<DateCalendarData, LocalDay>();

  protected onKey(event: KeyboardEvent): void {
    const isErasing = event.key === 'Backspace' || event.key === 'Delete';
    const isText = event.key.length === 1 && event.key !== ' ';
    const isShortcut = event.ctrlKey || event.metaKey || event.altKey;

    if (isShortcut || !(isErasing || isText)) {
      return;
    }

    event.preventDefault();
    this.surface.data.typeInstead(isErasing ? '' : event.key);
  }
}
