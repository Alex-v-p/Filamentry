/**
 * The one choice under "Fits filament on hand" (boards G30.3 and G33.16). The choice between
 * "Free filament only" and "Everything on the spools" is left out: the server still counts the
 * second like the first.
 */
import { Component, computed, inject, input } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import type { FilterDraft } from './filter-draft';
import { LoadedSpools, slotLine } from './slot-line';

@Component({
  selector: 'app-fits-choice',
  host: { class: 'block' },
  template: `
    <label class="check items-start py-2" [class.text-ink-2]="isUnavailable()">
      <input
        type="checkbox"
        [checked]="draft().filters().loaded"
        [disabled]="isUnavailable()"
        aria-describedby="slot-line"
        (change)="draft().change({ loaded: !draft().filters().loaded })"
      />

      <span class="col">
        <span>Only spools in the printer</span>

        <span class="s m" id="slot-line">
          @if (line(); as text) {
            {{ text }}
          } @else if (slots.problem()) {
            The slots didn’t load.
          } @else {
            <span class="skel block h-3.5 w-40" aria-label="Loading the slots"></span>
          }
        </span>
      </span>
    </label>
  `,
})
export class FitsChoice {
  readonly draft = input.required<FilterDraft>();

  private readonly api = inject(ApiClient);

  protected readonly slots = createResource<string, LoadedSpools>({
    params: () => 'slots',
    load: () => this.api.get('/api/v1/catalogue/slots'),
  });

  protected readonly line = computed(() => {
    const loaded = this.slots.data();

    return loaded ? slotLine(loaded) : null;
  });

  /** Nothing to choose; one that is already on can still be taken off. */
  protected readonly isUnavailable = computed(
    () => this.slots.data()?.can_be_chosen === false && !this.draft().filters().loaded,
  );
}
