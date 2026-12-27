import { Component, input, output } from '@angular/core';

import type { components } from '../../core/api/generated/api';
import { questionTitle } from './question-words';

type ShapeAnswer = components['schemas']['ShapeAnswer'];

const CHOICES: { value: ShapeAnswer; words: string; after: string }[] = [
  { value: 'yes', words: 'Yes', after: 'The figures stay, with the mark “Shape not checked”.' },
  {
    value: 'no',
    words: 'No',
    after: 'The figures become an old estimate. Slice the plate again before you plan it.',
  },
  {
    value: 'unknown',
    words: 'I don’t know',
    after: 'Also an old estimate, until you slice it again.',
  },
];

/** "Is this the shape you sliced?" (B102). Nothing is chosen beforehand. */
@Component({
  selector: 'app-shape-question',
  host: { class: 'panel col g8 p-5' },
  template: `
    <h2 class="t2">{{ title }}</h2>

    <fieldset class="col g8">
      <legend class="sr">{{ title }}</legend>

      @for (choice of choices; track choice.value) {
        <label class="radio">
          <input
            type="radio"
            name="shape-sliced"
            [checked]="choice.value === chosen()"
            (change)="answered.emit(choice.value)"
          />

          <span>
            {{ choice.words }}

            <span class="s m block">{{ choice.after }}</span>
          </span>
        </label>
      }
    </fieldset>
  `,
})
export class ShapeQuestion {
  readonly chosen = input<string | null | undefined>(null);

  readonly answered = output<ShapeAnswer>();

  protected readonly title = questionTitle('shape_sliced');

  protected readonly choices = CHOICES;
}
