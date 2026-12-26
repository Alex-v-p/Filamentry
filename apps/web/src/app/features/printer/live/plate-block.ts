/**
 * "On this plate", for a plate with several parts. Counts and the pieces of a project come with D10,
 * and the button to confirm with the result form.
 */
import { Component, computed, input } from '@angular/core';

import type { PrintData } from './page-types';

@Component({
  selector: 'app-plate-block',
  host: { class: 'panel col g8 p-5' },
  template: `
    <h2 class="t3">On this plate</h2>

    <ul class="col g4">
      @for (name of names(); track $index) {
        <li>{{ name }}</li>
      }
    </ul>
  `,
})
export class PlateBlock {
  readonly print = input.required<PrintData>();

  protected readonly names = computed(() =>
    this.print().contents.map((content) => content.part_name ?? content.model_name ?? 'Unknown'),
  );
}
