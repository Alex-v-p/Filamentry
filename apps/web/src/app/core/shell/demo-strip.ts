import { Component, computed, inject } from '@angular/core';

import { ApiClient } from '../api/api-client';
import { createResource } from '../data/resource';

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

  private readonly info = createResource({
    params: () => true,
    load: () => this.api.get('/api/v1/system/info'),
  });

  protected readonly isDemo = computed(() => this.info.data()?.demo === true);
}
