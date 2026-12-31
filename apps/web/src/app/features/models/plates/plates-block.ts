/** The "Plates" block of the revision that is shown (G4, M62). Only with more than one plate. */
import { Component, computed, input, output } from '@angular/core';

import { PlateFigureList } from './plate-figures';
import { revisionPlates } from './plate-data';

@Component({
  selector: 'app-plates-block',
  imports: [PlateFigureList],
  host: { class: 'block', '[class.hidden]': '!plates()' },
  template: `
    @if (plates(); as shown) {
      <section aria-labelledby="plates-title">
        <h2 id="plates-title" class="t3 mb-2">Plates</h2>

        <ul class="panel col">
          @for (plate of shown; track plate.plate_id) {
            <li class="col g4 border-line px-3 py-2 not-first:border-t">
              <h3 class="[overflow-wrap:anywhere]">
                <b>Plate {{ plate.number }}{{ plate.name ? ', ' + plate.name : '' }}</b>
              </h3>

              <app-plate-figure-list
                [modelId]="modelId()"
                [revisionId]="revisionId()"
                [plate]="plate"
                [compact]="true"
                [files]="data.data()!.files"
                (changed)="refresh()"
              />
            </li>
          }
        </ul>
      </section>
    }
  `,
})
export class PlatesBlock {
  readonly modelId = input.required<string>();

  readonly revisionId = input.required<string | null>();

  /** Something of the model was saved: the page reads it again. */
  readonly changed = output<void>();

  protected readonly data = revisionPlates(
    () => this.modelId(),
    () => this.revisionId(),
  );

  protected readonly plates = computed(() => {
    const plates = this.data.data()?.plates ?? [];

    return plates.length > 1 ? plates : null;
  });

  protected refresh(): void {
    this.data.reload();
    this.changed.emit();
  }
}
