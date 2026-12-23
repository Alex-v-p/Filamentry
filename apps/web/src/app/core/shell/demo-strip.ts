import { Component, computed, effect, inject } from '@angular/core';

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
    // Read again when the server is back: it may have restarted with other data.
    params: () => this.connection.restored(),
    load: () => this.api.get('/api/v1/system/info'),
    keepPrevious: true,
  });

  protected readonly isDemo = computed(() => this.info.data()?.demo === true);

  constructor() {
    effect((onCleanup) => {
      if (this.info.status() !== 'failed') {
        return;
      }

      const retry = setTimeout(() => this.info.reload(), RETRY_MS);

      onCleanup(() => clearTimeout(retry));
    });
  }
}
