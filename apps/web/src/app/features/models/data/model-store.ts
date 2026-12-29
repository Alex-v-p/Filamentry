import { DOCUMENT } from '@angular/common';
import { DestroyRef, Injectable, computed, effect, inject, signal, untracked } from '@angular/core';

import { EMPTY, expand, forkJoin, map, reduce } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { createResource } from '../../../core/data/resource';
import { GoneItems } from '../../../shared/ui/toast';
import type { ModelHead } from './model-types';

const REFRESH_MS = 60_000;

/** ASSUMPTION(builds-list): a model has at most this many builds among the newest of each list. */
const MOST_LISTED = 200;

type ModelPrint = components['schemas']['ModelPrintRow'];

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

  /** Print amounts and plate links, shared by Print history and Plates. */
  readonly printerHistory = createResource({
    params: () => {
      const id = this.modelId();

      return id && this.detail.data() ? { id, at: this.detail.updatedAt() } : undefined;
    },
    load: ({ id }) =>
      this.printHistoryPage(id, 0).pipe(
        expand(({ offset, items, total }) => {
          const next = offset + items.length;

          return items.length && next < total ? this.printHistoryPage(id, next) : EMPTY;
        }),
        reduce((prints, { items }) => prints.concat(items), [] as ModelPrint[]),
      ),
    keepPrevious: true,
  });

  /**
   * The builds of a model with several parts. Read again with each read of the model page, also
   * when the model itself is unchanged.
   */
  readonly builds = createResource({
    params: () => {
      const data = this.data();

      return data?.parts ? { id: data.model.id, readAt: this.page.updatedAt() } : undefined;
    },
    load: ({ id }) =>
      forkJoin([this.listBuilds('open'), this.listBuilds('finished')]).pipe(
        map(([open, closed]) => [...open, ...closed].filter((build) => build.model_id === id)),
      ),
    keepPrevious: true,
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

  private printHistoryPage(id: string, offset: number) {
    return this.api.get('/api/v1/printer/models/{model_id}/prints', {
      path: { model_id: id },
      query: { limit: 200, offset },
    });
  }

  private listBuilds(show: 'open' | 'finished') {
    return this.api
      .get('/api/v1/planner/projects', { query: { show, sort: 'newest', limit: MOST_LISTED } })
      .pipe(map((page) => page.items));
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
