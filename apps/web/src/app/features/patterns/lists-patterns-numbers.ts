/** Board P12: numbers, dates and how sure they are. */
import { Component } from '@angular/core';

import {
  formatGramsAmount,
  formatGramsDifference,
  formatGramsTotal,
} from '../../shared/ui/numbers/amounts';
import { aboutAmount, earlierPrintsCaption } from '../../shared/ui/numbers/certainty';
import { TagList } from '../../shared/ui/lists/tag-list';
import { Figure } from '../../shared/ui/numbers/figure';
import { Hatch } from '../../shared/ui/numbers/hatch';
import { SampleMark } from '../../shared/ui/numbers/sample-mark';
import { TimeText } from '../../shared/ui/numbers/time-text';
import { formatDayPeriod, formatTimePeriod } from '../../shared/ui/numbers/times';
import {
  formatCount,
  formatMoney,
  formatPercent,
  formatPrintTime,
  formatTemperature,
} from '../../shared/ui/numbers/units';
import { WeightAgeText } from '../../shared/ui/numbers/weight-age';
import { PatternCell } from './lists-patterns-cell';

const DAY_MS = 86_400_000;

const PLATES = { one: 'plate', many: 'plates' };

@Component({
  selector: 'app-lists-patterns-numbers',
  imports: [Figure, Hatch, PatternCell, SampleMark, TagList, TimeText, WeightAgeText],
  templateUrl: './lists-patterns-numbers.html',
  host: { class: 'col g32' },
})
export class ListsPatternsNumbers {
  private readonly now = Date.now();

  protected readonly measured = formatGramsAmount('192');

  protected readonly estimated = formatGramsAmount('12.7', 'exact');

  protected readonly entered = formatGramsAmount('800');

  protected readonly fromPrints = aboutAmount(formatGramsAmount('13', 'estimate'));

  protected readonly earlier = earlierPrintsCaption(3);

  protected readonly partly = formatGramsTotal(['12.5', null], PLATES);

  protected readonly short = formatGramsAmount('-16', 'free');

  protected readonly zero = formatGramsAmount('0');

  protected readonly difference = formatGramsDifference('155', '158');

  protected readonly simulated = formatPercent(24);

  protected readonly twoDaysAgo = this.ago(2);

  protected readonly longAgo = this.ago(94);

  // Around "now", so that each wording stays visible on any day.
  protected readonly moments = [
    { label: 'Live, 8 s', value: this.ago(8 / 86_400), style: 'live' as const },
    { label: 'Under a minute', value: this.ago(20 / 86_400), style: 'recent' as const },
    { label: 'Under an hour', value: this.ago(5 / 1440), style: 'recent' as const },
    { label: 'Ahead today or tomorrow', value: this.ago(-2 / 24), style: 'moment' as const },
    { label: 'Yesterday', value: this.ago(1), style: 'moment' as const },
    { label: 'Within 6 days ahead', value: this.ago(-4), style: 'moment' as const },
    { label: 'Other day', value: this.ago(14), style: 'moment' as const },
    { label: 'Other year', value: this.ago(400), style: 'moment' as const },
    { label: 'Unknown', value: null, style: 'recent' as const },
  ];

  protected readonly amounts = [
    ['Under 1 minute', formatPrintTime(45)],
    ['Under 1 hour', formatPrintTime(45 * 60)],
    ['From 1 hour', formatPrintTime(75 * 60)],
    ['Long', formatPrintTime(76 * 3600 + 38 * 60)],
    ['Whole hours', formatPrintTime(7200)],
    ['Filament', formatGramsAmount('1214')],
    ['Exact filament', formatGramsAmount('1081.47', 'exact')],
    ['Reserved', formatGramsAmount('173.2', 'reserved')],
    ['Free to use', formatGramsAmount('18.9', 'free')],
    ['Progress', formatPercent(24)],
    ['Temperature', formatTemperature(205)],
    ['Money', formatMoney('0.34')],
    ['Counts', `${formatCount(1, PLATES)}, ${formatCount(12, PLATES)}, ${formatCount(0, PLATES)}`],
    ['A period', formatTimePeriod('07:00', '08:00')],
    [
      'A period of days',
      formatDayPeriod('2026-01-05T12:00:00Z', '2026-01-14T12:00:00Z', Date.UTC(2026, 0, 15)),
    ],
  ];

  private ago(days: number): string {
    return new Date(this.now - days * DAY_MS).toISOString();
  }
}
