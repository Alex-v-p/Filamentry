import { Component, computed, input, output } from '@angular/core';

import type { components } from '../../core/api/generated/api';
import { questionTitle } from './question-words';
import { ShapeQuestion } from './shape-question';

type Schemas = components['schemas'];

type ProjectChoice = Schemas['ProjectChoice'];
type ShapeAnswer = Schemas['ShapeAnswer'];

export type ProjectAnswer = { which_project: ProjectChoice } | { shape_sliced: ShapeAnswer };

const PROJECTS: { value: ProjectChoice; words: string }[] = [
  { value: 'new', words: 'The file I am adding' },
  { value: 'here', words: 'The project that is here' },
  { value: 'later', words: 'Decide later' },
];

/** "Which one is your project now?" (B104); "Is this the shape you sliced?" is its own piece. */
@Component({
  selector: 'app-project-question',
  imports: [ShapeQuestion],
  host: { class: 'block' },
  template: `
    @if (code() === 'shape_sliced') {
      <app-shape-question
        [chosen]="chosen()"
        (answered)="answered.emit({ shape_sliced: $event })"
      />
    } @else {
      <div class="panel col g8 p-5">
        <h2 class="t2">{{ title() }}</h2>

        <fieldset class="col g8">
          <legend class="sr">{{ title() }}</legend>

          @for (project of projects; track project.value) {
            <label class="radio">
              <input
                type="radio"
                name="which-project"
                [checked]="project.value === chosen()"
                (change)="answered.emit({ which_project: project.value })"
              />

              <span>{{ project.words }}</span>
            </label>
          }
        </fieldset>
      </div>
    }
  `,
})
export class ProjectQuestion {
  readonly code = input.required<'which_project' | 'shape_sliced'>();

  /** Nothing is chosen beforehand. */
  readonly chosen = input<string | null | undefined>(null);

  readonly answered = output<ProjectAnswer>();

  protected readonly title = computed(() => questionTitle(this.code()));

  protected readonly projects = PROJECTS;
}
