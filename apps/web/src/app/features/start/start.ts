import { httpResource } from '@angular/common/http';
import { Component, computed } from '@angular/core';

import type { components } from '../../core/api/generated/api';

type SystemInfo = components['schemas']['SystemInfo'];

/** Placeholder page: proves that the web app reaches the API. The approved design replaces it. */
@Component({
  selector: 'app-start',
  template: `
    <main class="p-8">
      <h1 class="text-2xl font-semibold">Filamentry</h1>

      <p role="status">{{ message() }}</p>
    </main>
  `,
})
export class Start {
  private readonly info = httpResource<SystemInfo>(() => '/api/v1/system/info');

  protected readonly message = computed(() => {
    if (this.info.isLoading()) return 'Connecting…';

    // A refusal such as "sign in first" is an answer too: the API is reachable.
    const isReachable = this.info.hasValue() || this.info.statusCode() === 401;

    return isReachable ? 'The app is running.' : 'The app cannot reach its server.';
  });
}
