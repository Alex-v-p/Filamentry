import { Injectable, computed, inject } from '@angular/core';

import { ApiClient } from '../api/api-client';
import type { components } from '../api/generated/api';
import { SessionStore } from '../auth/session-store';
import { keepFresh } from '../data/freshness';
import { createResource } from '../data/resource';
import { withAnswerLimit } from '../saves/answer-limit';
import { Connection } from '../shell/connection';

export type AiSettings = components['schemas']['AiSettingsPage'];
export type AiPart = components['schemas']['AiPart'];

/** Availability of new AI work only. Kept results and rules don't depend on the node. */
export function available(settings: AiSettings | undefined, part: AiPart): boolean {
  if (!settings?.ai_on) {
    return false;
  }

  const feature = settings.parts.find((entry) => entry.part === part);
  const state = settings.node.state;

  return (
    !!feature?.is_on &&
    feature.blocked_by === null &&
    (settings.sample_ai_on || state === 'ready' || state === 'unknown')
  );
}

@Injectable({ providedIn: 'root' })
export class AiState {
  private readonly api = inject(ApiClient);
  private readonly session = inject(SessionStore);
  private readonly connection = inject(Connection);

  readonly settings = createResource({
    params: () => (this.session.state() === 'signed_in' ? this.connection.restored() : undefined),
    load: () => withAnswerLimit(this.api.get('/api/v1/ai/settings')),
  });

  readonly sample = computed(() => !!this.settings.data()?.sample_ai_on);
  readonly answers = computed(() => this.canUse('answers'));
  readonly tags = computed(() => this.canUse('tags'));
  readonly descriptions = computed(() => this.canUse('descriptions'));
  readonly meaning = computed(() => this.canUse('meaning'));

  constructor() {
    keepFresh(this.settings, { everyMs: 60_000 });
  }

  canUse(part: AiPart): boolean {
    return !this.connection.isOffline() && available(this.settings.data(), part);
  }

  refresh(): void {
    this.settings.reload();
  }
}
