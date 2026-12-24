/**
 * Stands in for the model page, so that tiles lead somewhere: the model's name, and it counts as
 * opened. The model page (D2) replaces this file.
 */
import { Component, computed, effect, inject, untracked } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, RouterLink } from '@angular/router';

import { ApiClient } from '../../core/api/api-client';
import { createResource } from '../../core/data/resource';
import { PageChrome } from '../../core/shell/page-chrome';
import { ProblemBlock } from '../../shared/ui/feedback';

@Component({
  selector: 'app-model-placeholder',
  imports: [ProblemBlock, RouterLink],
  template: `
    <app-problem-block [level]="1" icon="q" [heading]="heading()" text="This page isn't built yet.">
      <a class="btn" routerLink="/">Go to Library</a>
    </app-problem-block>
  `,
})
export class ModelPlaceholder {
  private readonly api = inject(ApiClient);

  private readonly route = inject(ActivatedRoute);

  // The id stands on the parent route, whatever follows it in the address.
  private readonly params = toSignal((this.route.parent ?? this.route).paramMap);

  private readonly modelId = computed(() => this.params()?.get('id') ?? undefined);

  private readonly model = createResource({
    params: () => this.modelId(),
    load: (id) => this.api.get('/api/v1/library/models/{model_id}', { path: { model_id: id } }),
  });

  protected readonly heading = computed(() => this.model.data()?.name ?? 'Model');

  constructor() {
    inject(PageChrome).describe(() => ({ title: this.heading() }));

    effect(() => {
      const id = this.modelId();

      if (id) {
        untracked(() => this.markOpened(id));
      }
    });
  }

  private markOpened(modelId: string): void {
    const path = { model_id: modelId };

    // Only "Recently opened" depends on it, so a failure says nothing.
    this.api
      .post('/api/v1/library/models/{model_id}/opened', { path })
      .subscribe({ error: () => undefined });
  }
}
