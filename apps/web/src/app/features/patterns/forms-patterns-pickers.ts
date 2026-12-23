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
  HoursRow,
  PickList,
  StepperField,
  TimeField,
  dayAndTimeRules,
} from '../../shared/ui/forms';
import { DateCalendar, DateCalendarData } from '../../shared/ui/forms/pickers/date-calendar';
import { DateRangePanel, DateRangePanelData } from '../../shared/ui/forms/pickers/date-range-panel';
import { timeListData } from '../../shared/ui/forms/pickers/time-list';
import { PatternsBlock, PatternsSurface, PatternsTyped } from './forms-patterns-block';

const TODAY = '2026-01-15';

const nothing = () => undefined;

/** The preview shows both themes at once, so these repeat the theme tokens as values. */
const LIGHT_PREVIEW = {
  background: '#F3F4F2',
  '--surface': '#FFFFFF',
  '--ground': '#F3F4F2',
  '--line-strong': '#767D78',
  '--fil-ring': '#767D78',
};
const DARK_PREVIEW = {
  background: '#161917',
  '--surface': '#1F2321',
  '--ground': '#161917',
  '--line-strong': '#7B847E',
  '--fil-ring': '#A9B1AB',
};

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
    PatternsSurface,
    PatternsTyped,
    SpoolGlyph,
    StepperField,
    TimeField,
  ],
  templateUrl: './forms-patterns-pickers.html',
})
export class FormsPatternsPickers {
  protected readonly previews = [LIGHT_PREVIEW, DARK_PREVIEW];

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

  protected readonly count = () => of(4);

  protected readonly calendar = DateCalendar;

  protected readonly calendarData: DateCalendarData = {
    rules: { today: TODAY, earliest: TODAY },
    selected: '2026-01-19',
    choose: nothing,
    typeInstead: nothing,
  };

  protected readonly rangePanel = DateRangePanel;

  protected readonly rangeData: DateRangePanelData = {
    rules: { today: TODAY, earliest: '2021-01-15' },
    range: { from: '2026-01-05', to: '2026-01-14' },
    noun: ['print', 'prints'],
    count: this.count,
    apply: nothing,
  };

  protected readonly timeList = PickList;

  protected readonly timeData = timeListData({
    label: 'From',
    selected: '18:15',
    now: '18:16',
    isEnd: false,
    choose: nothing,
    typeInstead: nothing,
    leave: nothing,
  });
}
