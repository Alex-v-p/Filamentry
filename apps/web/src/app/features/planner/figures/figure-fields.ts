/** Grams per colour and the print time (D5, "Typing figures"). Nothing is filled in beforehand. */
import { Component, computed, input, signal } from '@angular/core';

import { toThousandths } from '../../../core/format/decimal';
import { DurationField, GramsField } from '../../../shared/ui/forms';
import { filamentName, type FigureLine, type TypedFigures } from './plate-figures';

const MOST_GRAMS = toThousandths('9999.99')!;

@Component({
  selector: 'app-planner-figure-fields',
  imports: [DurationField, GramsField],
  host: { class: 'col g12' },
  template: `
    @for (line of lines(); track line.channel) {
      <app-grams-field
        [label]="lines().length > 1 ? 'Grams of ' + name(line) : 'Grams'"
        [value]="grams()[line.channel] ?? null"
        (valueChange)="setGrams(line.channel, $event)"
      />
    }

    <app-duration-field label="Print time" [(value)]="seconds" />

    @if (mistake()) {
      <p class="err-t" role="alert">{{ mistake() }}</p>
    }
  `,
})
export class FigureFields {
  readonly lines = input.required<readonly FigureLine[]>();

  protected readonly grams = signal<Readonly<Record<number, string | null>>>({});

  protected readonly seconds = signal<number | null>(null);

  private readonly tried = signal(false);

  readonly isChanged = computed(
    () => this.seconds() !== null || Object.values(this.grams()).some((one) => one !== null),
  );

  private readonly wrong = computed(() => {
    const amounts = this.lines().map((line) => toThousandths(this.grams()[line.channel]));

    if (amounts.some((one) => one === null || one <= 0n || one > MOST_GRAMS)) {
      return this.lines().length > 1
        ? 'Enter the grams of every colour, 0.01 to 9,999.99 g.'
        : 'Enter the grams, 0.01 to 9,999.99 g.';
    }

    return (this.seconds() ?? 0) < 60 ? 'Enter the print time, at least 1 minute.' : null;
  });

  protected readonly mistake = computed(() => (this.tried() ? this.wrong() : null));

  protected readonly name = filamentName;

  protected setGrams(channel: number, value: string | null): void {
    this.grams.update((grams) => ({ ...grams, [channel]: value }));
  }

  /** What was typed; null when something is missing, and then the fields say so. */
  read(): TypedFigures | null {
    this.tried.set(true);

    if (this.wrong() !== null) {
      return null;
    }

    return {
      grams: this.lines().map((line) => this.grams()[line.channel]!),
      seconds: this.seconds()!,
    };
  }
}
