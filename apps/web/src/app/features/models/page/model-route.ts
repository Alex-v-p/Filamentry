import { Component, computed, inject } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute } from '@angular/router';

import { ModelFrame } from './model-frame';

/**
 * Another model gets a frame of its own, although the router keeps this route. A save without an
 * answer goes on with the data it started from, so that data must never become another model's.
 */
@Component({
  selector: 'app-model-route',
  imports: [ModelFrame],
  template: `
    @for (id of modelIds(); track id) {
      <app-model-frame />
    }
  `,
})
export class ModelRoute {
  private readonly params = toSignal(inject(ActivatedRoute).paramMap, { requireSync: true });

  protected readonly modelIds = computed(() => [this.params().get('id')]);
}
