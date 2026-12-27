import { Component, inject, output, signal } from '@angular/core';
import { map } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';

export interface FoundModel {
  id: string;
  name: string;
}

const SHOWN = 8;

/** "Another model": find one by its name (B29.5). */
@Component({
  selector: 'app-model-search',
  host: { class: 'col g8' },
  template: `
    <label class="field">
      <span class="lab">A model you have</span>

      <span class="input">
        <input
          type="search"
          autocomplete="off"
          placeholder="Type its name"
          [value]="text()"
          (input)="text.set($any($event.target).value)"
        />
      </span>
    </label>

    @if (models.problem()) {
      <p class="s">The search didn’t load. {{ models.problem()!.detail }}</p>
    } @else if (models.data(); as found) {
      @for (model of found; track model.id) {
        <button type="button" class="btn sm quiet justify-start" (click)="chosen.emit(model)">
          {{ model.name }}
        </button>
      } @empty {
        <p class="s m">No model has that in its name.</p>
      }
    }
  `,
})
export class ModelSearch {
  private readonly api = inject(ApiClient);

  readonly chosen = output<FoundModel>();

  protected readonly text = signal('');

  protected readonly models = createResource<string, FoundModel[]>({
    params: () => this.text().trim() || undefined,
    load: (text) =>
      this.api
        .get('/api/v1/library/models', { query: { text, limit: SHOWN } })
        .pipe(map((list) => list.items.map(({ id, name }) => ({ id, name })))),
  });
}
