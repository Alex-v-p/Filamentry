import { Pipe, PipeTransform } from '@angular/core';

import { CountWords, GramsKind, formatGramsAmount } from './amounts';
import {
  formatCount,
  formatMoney,
  formatPercent,
  formatPrintTime,
  formatTemperature,
} from './units';

const UNKNOWN = 'Unknown';

@Pipe({ name: 'gramAmount' })
export class GramAmountPipe implements PipeTransform {
  transform(value: string | null | undefined, kind: GramsKind = 'onSpool'): string {
    return formatGramsAmount(value, kind) ?? UNKNOWN;
  }
}

@Pipe({ name: 'printTime' })
export class PrintTimePipe implements PipeTransform {
  transform(seconds: number | null | undefined): string {
    return formatPrintTime(seconds) ?? UNKNOWN;
  }
}

@Pipe({ name: 'percentage' })
export class PercentPipe implements PipeTransform {
  transform(percent: number | null | undefined): string {
    return formatPercent(percent) ?? UNKNOWN;
  }
}

@Pipe({ name: 'temperature' })
export class TemperaturePipe implements PipeTransform {
  transform(celsius: number | null | undefined): string {
    return formatTemperature(celsius) ?? UNKNOWN;
  }
}

@Pipe({ name: 'euros' })
export class EurosPipe implements PipeTransform {
  transform(euros: string | null | undefined): string {
    return formatMoney(euros) ?? UNKNOWN;
  }
}

@Pipe({ name: 'counted' })
export class CountedPipe implements PipeTransform {
  transform(count: number | null | undefined, words: CountWords): string {
    return formatCount(count, words) ?? UNKNOWN;
  }
}
