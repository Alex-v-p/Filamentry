import { Component, input, model } from '@angular/core';

import type { StartWith } from '../../core/auth/session-store';

const CHOICES: readonly { value: StartWith; title: string; text: string }[] = [
  {
    value: 'demo',
    title: 'Demo data',
    text: '13 sample models and 7 spools to look around with. You can remove them later in one step.',
  },
  { value: 'empty', title: 'An empty library', text: 'Add your own models straight away.' },
];

/** What a first setup begins with (docs/design/D9.md, F4 and F5). */
@Component({
  selector: 'app-start-choice',
  host: { class: 'block' },
  template: `
    <fieldset class="col g8">
      <legend class="lab mb-2">Start with</legend>

      @for (choice of choices; track choice.value) {
        <label class="panel row top g12 cursor-pointer p-4">
          <input
            type="radio"
            name="start-with"
            class="mt-1 flex-none"
            [value]="choice.value"
            [checked]="choice.value === chosen()"
            [disabled]="isLocked()"
            (change)="chosen.set(choice.value)"
          />

          <span class="grow">
            <span class="b block">{{ choice.title }}</span>
            <span class="s m block">{{ choice.text }}</span>
          </span>
        </label>
      }
    </fieldset>
  `,
})
export class StartChoice {
  readonly chosen = model.required<StartWith>();

  readonly isLocked = input(false);

  protected readonly choices = CHOICES;
}
