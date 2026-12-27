/** Notes of the model. The description stands under the name. */
import { Component, inject } from '@angular/core';

import { ModelStore } from '../data/model-store';
import { FoldedText } from './folded-text';

@Component({
  selector: 'app-model-texts',
  imports: [FoldedText],
  template: `
    @if (store.data(); as data) {
      <section aria-labelledby="notes-title">
        <h2 id="notes-title" class="t3 mb-2">Notes</h2>

        @if (data.model.notes; as notes) {
          <app-folded-text name="notes" [text]="notes" />
        } @else {
          <p class="m">No notes.</p>
        }
      </section>
    }
  `,
})
export class ModelTexts {
  protected readonly store = inject(ModelStore);
}
