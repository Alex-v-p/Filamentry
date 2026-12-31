import { Component, computed, input, signal } from '@angular/core';

import { toThousandths } from '../../../core/format/decimal';
import { SubmitFieldDirective, type SubmitIssue } from '../../../shared/ui/forms';
import { parseDuration } from '../../../shared/ui/forms/values/duration-text';
import { parseEstimateGrams } from '../../../shared/estimate/estimate-values';
import { filamentName, type FigureLine, type TypedFigures } from './plate-figures';

const MOST_GRAMS = toThousandths('9999.99')!;

@Component({
  selector: 'app-planner-figure-fields',
  imports: [SubmitFieldDirective],
  host: { class: 'col g12' },
  template: `
    @for (line of lines(); track line.channel) {
      <label class="col g4" [appSubmitField]="'channel-' + line.channel + '.grams'">
        {{ lines().length > 1 ? 'Grams of ' + name(line) : 'Grams' }}
        <input
          class="input min-h-11"
          type="text"
          inputmode="decimal"
          placeholder="Unknown"
          [value]="grams()[line.channel] ?? ''"
          (input)="setGrams(line.channel, $any($event.target).value)"
        />
      </label>
    }

    <div class="row wrap g8" appSubmitField="duration_s">
      <label class="col g4">
        Hours
        <input
          class="input min-h-11 w-24"
          type="text"
          inputmode="numeric"
          [value]="hours()"
          (input)="hours.set($any($event.target).value)"
        />
      </label>

      <label class="col g4">
        Minutes
        <input
          class="input min-h-11 w-24"
          type="text"
          inputmode="numeric"
          [value]="minutes()"
          (input)="minutes.set($any($event.target).value)"
        />
      </label>
    </div>
  `,
})
export class FigureFields {
  readonly lines = input.required<readonly FigureLine[]>();
  protected readonly grams = signal<Record<number, string>>({});
  protected readonly hours = signal('');
  protected readonly minutes = signal('');
  protected readonly name = filamentName;

  private readonly duration = computed(() =>
    parseDuration({ hours: this.hours(), minutes: this.minutes() }),
  );

  readonly isChanged = computed(() =>
    Boolean(
      this.hours() || this.minutes() || Object.values(this.grams()).some((one) => one.trim()),
    ),
  );

  readonly issues = computed<SubmitIssue[]>(() => {
    const issues: SubmitIssue[] = [];
    let hasGrams = false;

    for (const line of this.lines()) {
      const field = `channel-${line.channel}.grams`;
      const parsed = parseEstimateGrams(this.grams()[line.channel] ?? '');
      hasGrams ||= parsed.value !== null;
      const amount = toThousandths(parsed.value);
      if (parsed.problem) {
        issues.push({ field, message: parsed.problem });
      } else if (amount !== null && (amount <= 0n || amount > MOST_GRAMS)) {
        issues.push({ field, message: 'Enter more than 0 and at most 9,999.99 g.' });
      }
    }

    const problem = this.duration().problem;
    if (problem) {
      issues.push({ field: 'duration_s', message: problem });
    }

    if (!issues.length && !hasGrams && this.duration().value === null) {
      issues.push({
        field: `channel-${this.lines()[0]?.channel}.grams`,
        message: 'Enter the grams of one colour or the print time.',
      });
    }

    return issues;
  });

  useEstimate(
    values: readonly (string | null | undefined)[],
    seconds: number | null | undefined,
  ): void {
    this.lines().forEach((line, i) => {
      if (!this.grams()[line.channel] && values[i]) this.setGrams(line.channel, values[i]!);
    });
    if (seconds && !this.hours() && !this.minutes()) {
      const minutes = Math.ceil(seconds / 60);
      this.hours.set(String(Math.floor(minutes / 60)));
      this.minutes.set(String(minutes % 60));
    }
  }
  protected setGrams(channel: number, value: string): void {
    this.grams.update((grams) => ({ ...grams, [channel]: value }));
  }

  read(): TypedFigures {
    return {
      grams: this.lines().map((line) => parseEstimateGrams(this.grams()[line.channel] ?? '').value),
      seconds: this.duration().value,
    };
  }
}
