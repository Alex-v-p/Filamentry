/** "How much is on it?" with its three answers and what each asks for (H16.1 to H16.3). */
import { Component, input } from '@angular/core';
import { FieldTree, FormField } from '@angular/forms/signals';

import { GramsField, SegmentedField } from '../../../shared/ui/forms';
import type { HowMuch, TareAnswer } from './add-values';

interface Answer {
  value: HowMuch;

  text: string;

  hint: string;
}

const ANSWERS: readonly Answer[] = [
  { value: 'weigh', text: 'I can weigh it', hint: '' },
  {
    value: 'rough',
    text: 'I know roughly how much',
    hint: 'You enter the grams, marked as a rough guess',
  },
  { value: 'unknown', text: 'I don’t know yet', hint: 'You can weigh it later' },
];

@Component({
  selector: 'app-how-much-fields',
  imports: [FormField, GramsField, SegmentedField],
  host: { class: 'block' },
  template: `
    <fieldset class="col g8">
      <legend class="lab mb-2">How much is on it?</legend>

      @for (answer of answers; track answer.value) {
        <label class="radio">
          <input
            type="radio"
            name="how-much"
            [checked]="howMuch()().value() === answer.value"
            [disabled]="locked()"
            (change)="howMuch()().value.set(answer.value)"
          />

          <span>
            {{ answer.text }}

            @if (answer.hint) {
              <span class="s m block">{{ answer.hint }}</span>
            }
          </span>
        </label>

        @if (howMuch()().value() === answer.value) {
          <div class="col g12 pl-8">
            @if (answer.value === 'weigh') {
              <app-grams-field
                label="Weight on the scale"
                hint="Spool and filament together"
                [formField]="gross()"
              />

              <app-segmented-field
                label="Empty spool"
                [choices]="tareChoices"
                [formField]="tareAnswer()"
              />

              @if (tareAnswer()().value() === 'know') {
                <app-grams-field
                  label="Empty weight"
                  hideLabel
                  hint="On the maker’s label, or weigh an empty one"
                  [formField]="tare()"
                />
              }
            } @else if (answer.value === 'rough') {
              <app-grams-field
                label="About how much?"
                hint="Marked as rough. Plans may use it, and ask you to weigh it first."
                [formField]="rough()"
              />
            } @else {
              <p class="s m">Plans leave it out until you weigh it</p>
            }
          </div>
        }
      }
    </fieldset>
  `,
})
export class HowMuchFields {
  readonly howMuch = input.required<FieldTree<HowMuch>>();

  readonly gross = input.required<FieldTree<string | null>>();

  readonly tareAnswer = input.required<FieldTree<TareAnswer>>();

  readonly tare = input.required<FieldTree<string | null>>();

  readonly rough = input.required<FieldTree<string | null>>();

  readonly locked = input(false);

  protected readonly answers = ANSWERS;

  protected readonly tareChoices = [
    { value: 'know' as const, text: 'I know it' },
    { value: 'unknown' as const, text: 'I don’t know' },
  ];
}
