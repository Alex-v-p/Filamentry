import { Component, computed, input, output } from '@angular/core';

import type { components } from '../../core/api/generated/api';
import { questionTitle } from './question-words';

type Schemas = components['schemas'];

type ProjectChoice = Schemas['ProjectChoice'];
type ShapeAnswer = Schemas['ShapeAnswer'];

export type ProjectAnswer = { which_project: ProjectChoice } | { shape_sliced: ShapeAnswer };

/** "Which one is your project now?" (B104) and "Is this the shape you sliced?" (B102). */
@Component({
  selector: 'app-project-question',
  host: { class: 'panel col g8 p-5' },
  template: `
    <h2 class="t2">{{ title() }}</h2>

    <fieldset class="col g8">
      <legend class="sr">{{ title() }}</legend>

      @for (option of options(); track option.value) {
        <label class="radio">
          <input
            type="radio"
            [name]="code()"
            [checked]="option.value === chosen()"
            (change)="answered.emit(option.answer)"
          />

          <span>{{ option.words }}</span>
        </label>
      }
    </fieldset>
  `,
})
export class ProjectQuestion {
  readonly code = input.required<'which_project' | 'shape_sliced'>();

  /** Nothing is chosen beforehand. */
  readonly chosen = input<string | null | undefined>(null);

  readonly answered = output<ProjectAnswer>();

  protected readonly title = computed(() => questionTitle(this.code()));

  protected readonly options = computed<{ value: string; words: string; answer: ProjectAnswer }[]>(
    () => {
      if (this.code() === 'which_project') {
        const choices: [ProjectChoice, string][] = [
          ['new', 'The file I am adding'],
          ['here', 'The project that is here'],
          ['later', 'Decide later'],
        ];

        return choices.map(([value, words]) => ({
          value,
          words,
          answer: { which_project: value },
        }));
      }

      const choices: [ShapeAnswer, string][] = [
        ['yes', 'Yes'],
        ['no', 'No'],
        ['unknown', 'I don’t know'],
      ];

      return choices.map(([value, words]) => ({ value, words, answer: { shape_sliced: value } }));
    },
  );
}
