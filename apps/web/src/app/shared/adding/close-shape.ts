import { Component, computed, input, output } from '@angular/core';

import type { components } from '../../core/api/generated/api';
import { WhichPlate } from './which-plate';

type Schemas = components['schemas'];

type Question = Schemas['filamentry__imports__schemas_adding__QuestionOut'];
type BelongsTo = Schemas['BelongsTo'];
type RevisionWords = Schemas['RevisionWords'];

const AFTER: Partial<Record<BelongsTo['kind'], string>> = {
  revision: 'It keeps its marks and gets the new grams and time.',
  new_revision: 'The shape changed. It starts as not printed.',
  new_model: 'Added on its own, not linked to the model.',
};

/** A shape that looks like one you have (B11): sliced again, a new revision or another model. */
@Component({
  selector: 'app-close-shape',
  imports: [WhichPlate],
  host: { class: 'col g12' },
  template: `
    <app-which-plate
      [question]="question()"
      [answer]="answer()"
      separateWords="A different model"
      [hints]="hints"
      (answered)="answered.emit($event)"
    />

    @if (isNewRevision()) {
      <div class="panel col g8 p-5">
        <label class="field">
          <span class="lab">Name of the revision (optional)</span>

          <input
            class="input"
            maxlength="120"
            [value]="words()?.label ?? ''"
            (input)="change('label', $event)"
          />
        </label>

        <label class="field">
          <span class="lab">What changed (optional)</span>

          <input
            class="input"
            maxlength="500"
            [value]="words()?.note ?? ''"
            (input)="change('note', $event)"
          />
        </label>
      </div>
    }
  `,
})
export class CloseShape {
  readonly question = input.required<Question>();

  readonly answer = input<BelongsTo | null>(null);

  readonly words = input<RevisionWords | null>(null);

  readonly answered = output<BelongsTo>();

  readonly worded = output<RevisionWords>();

  protected readonly hints = AFTER;

  protected readonly isNewRevision = computed(() => this.answer()?.kind === 'new_revision');

  protected change(field: 'label' | 'note', event: Event): void {
    const value = (event.target as HTMLInputElement).value;

    this.worded.emit({ ...this.words(), [field]: value.trim() ? value : null });
  }
}
