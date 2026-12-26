/** Notes of the model, folded after four lines. The description stands under the name. */
import { Component, inject, signal } from '@angular/core';

import { ModelStore } from '../data/model-store';

const FOLDED_FROM_CHARACTERS = 240;

const FOLDED_FROM_LINES = 4;

@Component({
  selector: 'app-model-texts',
  template: `
    @if (store.data(); as data) {
      <section aria-labelledby="notes-title">
        <h2 id="notes-title" class="t3 mb-2">Notes</h2>

        @if (data.model.notes; as notes) {
          <p class="[overflow-wrap:anywhere] whitespace-pre-line" [class.line-clamp-4]="!isOpen()">
            {{ notes }}
          </p>

          @if (isLong(notes)) {
            <button type="button" class="link" (click)="isOpen.set(!isOpen())">
              {{ isOpen() ? 'Show fewer' : 'Show all' }}
            </button>
          }
        } @else {
          <p class="m">No notes.</p>
        }
      </section>
    }
  `,
})
export class ModelTexts {
  protected readonly store = inject(ModelStore);

  protected readonly isOpen = signal(false);

  protected isLong(text: string): boolean {
    return text.length > FOLDED_FROM_CHARACTERS || text.split('\n').length > FOLDED_FROM_LINES;
  }
}
