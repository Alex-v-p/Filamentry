import { Component, signal } from '@angular/core';
import { form } from '@angular/forms/signals';
import { of } from 'rxjs';

import { SpoolGlyph } from '../../shared/ui/filament/spool-glyph';
import {
  ColourField,
  DateField,
  DateRangeFilter,
  DateTimeFields,
  DayAndTime,
  DayRange,
  DurationField,
  FilamentColour,
  HoursField,
  HoursGroup,
  HoursRow,
  StepperField,
  TimeField,
  dayAndTimeRules,
} from '../../shared/ui/forms';
import { DateCalendar, DateCalendarData } from '../../shared/ui/forms/pickers/date-calendar';
import { DateRangePanel, DateRangePanelData } from '../../shared/ui/forms/pickers/date-range-panel';
import { openTimeList } from '../../shared/ui/forms/pickers/time-list';
import { PatternsBlock, PatternsTyped } from './forms-patterns-block';
import { SurfacePreview, previewOf } from './surface-preview';

const TODAY = '2026-01-15';

const nothing = () => undefined;

/** Board P6: date, date range, time, hours, duration, colour. */
@Component({
  selector: 'app-forms-patterns-pickers',
  imports: [
    ColourField,
    DateField,
    DateRangeFilter,
    DateTimeFields,
    DurationField,
    HoursField,
    PatternsBlock,
    PatternsTyped,
    SpoolGlyph,
    StepperField,
    SurfacePreview,
    TimeField,
  ],
  templateUrl: './forms-patterns-pickers.html',
})
export class FormsPatternsPickers {
  protected readonly themes = ['light', 'dark'];

  protected readonly deadline = signal<string | null>('2026-01-19');

  protected readonly range = signal<DayRange | null>({ from: '2026-01-05', to: '2026-01-14' });

  protected readonly from = signal<string | null>('18:15');

  protected readonly printTime = signal<number | null>(7800);

  protected readonly swapTime = signal<number | null>(15);

  protected readonly colour = signal<FilamentColour | null>({ name: 'Sage', hex: '#93AD8C' });

  private readonly sinceValues = signal<DayAndTime>({ day: TODAY, time: '18:16' });

  protected readonly since = form(this.sinceValues, dayAndTimeRules);

  protected readonly hours = signal<readonly HoursRow[]>([
    { from: '07:00', to: '08:00' },
    { from: '18:00', to: '23:00' },
  ]);

  protected readonly overlappingHours = signal<readonly HoursRow[]>([
    { from: '07:00', to: '08:00' },
    { from: '07:30', to: '09:00' },
  ]);

  protected readonly saturdayHours = signal<readonly HoursRow[]>([{ from: '00:30', to: '09:00' }]);

  protected readonly fridayNight: HoursGroup[] = [
    { days: [4], rows: [{ from: '22:00', to: '01:00' }] },
  ];

  protected readonly count = () => of(4);

  protected readonly calendar = previewOf((surfaces) =>
    surfaces.open<DateCalendar, DateCalendarData>(DateCalendar, {
      kind: 'popover',
      title: 'Ready by',
      data: {
        rules: { today: TODAY, earliest: TODAY },
        selected: '2026-01-19',
        typeInstead: nothing,
      },
    }),
  );

  protected readonly rangePanel = previewOf((surfaces) =>
    surfaces.open<DateRangePanel, DateRangePanelData>(DateRangePanel, {
      kind: 'popover',
      title: 'Printed between',
      data: {
        rules: { today: TODAY, earliest: '2021-01-15' },
        range: { from: '2026-01-05', to: '2026-01-14' },
        noun: ['print', 'prints'],
        count: this.count,
      },
    }),
  );

  protected readonly timeList = previewOf((surfaces) =>
    openTimeList(surfaces, {
      label: 'From',
      origin: null as unknown as HTMLElement,
      selected: '18:15',
      now: '18:16',
      isEnd: false,
      typeInstead: nothing,
    }),
  );
}
