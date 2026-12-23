import { Component, computed, effect, inject, untracked } from '@angular/core';

import { ApiClient } from '../api/api-client';
import { createResource } from '../data/resource';
import { Connection } from './connection';

/** A failed read is tried again: simulated data must never pass for real. */
const RETRY_MS = 10_000;

/** Says that the data is made up. It can't be closed. */
@Component({
  selector: 'app-demo-strip',
  template: `
    @if (isDemo()) {
      <p class="demo">Demo data. The printer shown is a simulation.</p>
    }
  `,
  host: { class: 'block' },
})
export class DemoStrip {
  private readonly api = inject(ApiClient);

  private readonly connection = inject(Connection);

  private readonly info = createResource({
    params: () => ({}),
    load: () => this.api.get('/api/v1/system/info'),
  });

  protected readonly isDemo = computed(() => this.info.data()?.demo === true);

  constructor() {
    let restoredBefore = this.connection.restored();

    effect(() => {
      const restored = this.connection.restored();

      // The server may have restarted with other data. A refresh of the same question keeps its
      // answer when it fails, so the strip stays as long as the simulated data does.
      if (restored !== restoredBefore) {
        restoredBefore = restored;
        untracked(() => this.info.reload());
      }
    });

    effect((onCleanup) => {
      if (this.info.problem() === null) {
        return;
      }

      const retry = setTimeout(() => this.info.reload(), RETRY_MS);

      onCleanup(() => clearTimeout(retry));
    });
  }
}
