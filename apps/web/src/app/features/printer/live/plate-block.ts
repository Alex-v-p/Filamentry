/**
 * "On this plate", for a plate with several parts, with the pieces of the model's build when there
 * is one (D10, Q8).
 */
import { Component, computed, inject, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { printerLinks } from '../printer-links';
import type { PrintData } from './page-types';

@Component({
  selector: 'app-plate-block',
  imports: [RouterLink],
  host: { class: 'panel col g8 p-5' },
  template: `
    <h2 class="t3">On this plate</h2>

    <ul class="col g4">
      @for (part of parts(); track $index) {
        <li class="row sp g8">
          <span>{{ part.name }}</span>

          @if (part.ready) {
            <span class="s m">{{ part.ready }}</span>
          }
        </li>
      }
    </ul>

    @if (isUnknown()) {
      <p class="s m">How many pieces are ready is unknown.</p>
    } @else if (total(); as total) {
      <p class="b">{{ total }}</p>
      <a class="link s self-start" [routerLink]="links.model(print().model_id!)">Open the model</a>
    }
  `,
})
export class PlateBlock {
  private readonly api = inject(ApiClient);

  readonly print = input.required<PrintData>();

  protected readonly links = printerLinks;

  private readonly facts = createResource({
    params: () => this.print().model_id ?? undefined,
    load: (modelId) => this.api.get('/api/v1/catalogue/facts', { query: { model_ids: [modelId] } }),
  });

  private readonly pieces = computed(() => this.facts.data()?.[0]?.pieces);

  private readonly progress = createResource({
    params: () => this.pieces()?.value?.project_id,
    load: (project_id) =>
      this.api.get('/api/v1/planner/projects/{project_id}/progress', { path: { project_id } }),
  });

  protected readonly isUnknown = computed(
    () =>
      !!this.facts.problem() || !!this.progress.problem() || this.pieces()?.state === 'unavailable',
  );

  protected readonly total = computed(() => {
    const progress = this.progress.data();

    if (!progress) {
      return null;
    }

    const unknown = progress.plates_unknown
      ? `, unknown for ${progress.plates_unknown} ${progress.plates_unknown === 1 ? 'plate' : 'plates'}`
      : '';

    return `${progress.pieces_ready} of ${progress.pieces_needed} pieces${unknown}`;
  });

  protected readonly parts = computed(() => {
    const progress = this.progress.data()?.parts ?? [];

    return this.print().contents.map((content) => {
      const found = progress.find((part) => part.name === content.part_name);

      return {
        name: content.part_name ?? content.model_name ?? 'Unknown',
        ready: found ? `${found.ready} of ${found.needed} ready` : null,
      };
    });
  });
}
