import { DOCUMENT } from '@angular/common';
import { DestroyRef, Injectable, computed, effect, inject, signal, untracked } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { GoneItems } from '../../../shared/ui/toast';
import type { ModelHead } from './model-types';

const REFRESH_MS = 60_000;

/**
 * The data of the open model page, shared by everything on it. Provided by the model frame, so it
 * starts anew with another page. Sections load apart: the page itself, and the library's record
 * with the confirmed prints.
 */
@Injectable()
export class ModelStore {
  private readonly api = inject(ApiClient);

  private readonly gone = inject(GoneItems);

  private readonly document = inject(DOCUMENT);

  readonly modelId = signal<string | undefined>(undefined);

  readonly revisionId = signal<string | undefined>(undefined);

  readonly page = createResource({
    params: () => {
      const id = this.modelId();

      return id ? { id, rev: this.revisionId() } : undefined;
    },
    load: ({ id, rev }) =>
      this.api.get('/api/v1/catalogue/models/{model_id}/page', {
        path: { model_id: id },
        query: rev ? { rev } : {},
      }),
    keepPrevious: true,
  });

  /** The library's record: the only place with the confirmed prints of each revision. */
  readonly detail = createResource({
    params: () => this.modelId(),
    load: (id) => this.api.get('/api/v1/library/models/{model_id}', { path: { model_id: id } }),
  });

  /** Only the answer about the model that is open: an earlier model's is never shown. */
  readonly data = computed(() => {
    const data = this.page.data();

    return data?.model.id === this.modelId() ? data : undefined;
  });

  /** Deleted on another device, or it was never there. */
  readonly isGone = computed(() => this.page.problem()?.status === 404);

  readonly shownRevision = computed(() => {
    const data = this.data();

    return data?.revisions.find((revision) => revision.id === data.shown);
  });

  constructor() {
    this.refreshWhileVisible();

    effect(() => {
      const problem = this.page.problem();
      const id = this.modelId();

      // An open form then still shows the typed text ("Open again").
      if (problem && id) {
        untracked(() => this.gone.noteDeleted({ noun: 'model', id }, problem));
      }
    });
  }

  /** Shows a change of the model at once, before the server answers. A refusal reads it again. */
  changeModel(change: Partial<ModelHead>): void {
    this.page.change((page) => ({ ...page, model: { ...page.model, ...change } }));
  }

  reload(): void {
    this.page.reload();
    this.detail.reload();
  }

  private refreshWhileVisible(): void {
    const isVisible = () => this.document.visibilityState === 'visible';
    const refresh = () => {
      if (isVisible()) {
        this.reload();
      }
    };
    const timer = setInterval(refresh, REFRESH_MS);

    this.document.addEventListener('visibilitychange', refresh);

    inject(DestroyRef).onDestroy(() => {
      clearInterval(timer);
      this.document.removeEventListener('visibilitychange', refresh);
    });
  }
}
