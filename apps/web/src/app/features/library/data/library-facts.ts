/**
 * What fills in on the tiles after the list: prints, plan, filament and files. Every tile asks
 * for its own model; the questions go out together, and again every 30 s while the tile is there
 * and the page is visible (D1, "Freshness").
 */
import { DOCUMENT } from '@angular/common';
import { DestroyRef, Injectable, Signal, computed, inject, signal } from '@angular/core';
import { timeout } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { SessionCache } from '../../../core/data/session-cache';
import { Connection } from '../../../core/shell/connection';
import { DeviceCopy } from './device-copy';
import type { ModelFacts } from './library-types';

export type FactsState =
  { state: 'loading' } | { state: 'failed' } | { state: 'ready'; facts: ModelFacts };

export const FACTS_REFRESH_MS = 30_000;

/** The most ids one request takes. */
const IDS_PER_REQUEST = 100;

const LOADING: FactsState = { state: 'loading' };

const FAILED: FactsState = { state: 'failed' };

/** After this long a part counts as not loaded (D0, "Loading"). */
export const FACTS_ANSWER_WITHIN_MS = 30_000;

@Injectable({ providedIn: 'root' })
export class LibraryFacts {
  private readonly api = inject(ApiClient);

  private readonly document = inject(DOCUMENT);

  private readonly connection = inject(Connection);

  private readonly deviceCopy = inject(DeviceCopy);

  private readonly states = signal<ReadonlyMap<string, FactsState>>(new Map());

  /** How many tiles show each model. */
  private readonly watched = new Map<string, number>();

  private readonly asked = new Set<string>();

  private isAsking = false;

  private generation = 0;

  constructor() {
    const refresh = () => {
      if (this.document.visibilityState !== 'hidden') {
        this.load([...this.watched.keys()]);
      }
    };
    const timer = setInterval(refresh, FACTS_REFRESH_MS);
    const unregister = inject(SessionCache).register(() => {
      this.generation++;
      this.states.set(new Map());
    });

    inject(DestroyRef).onDestroy(() => {
      clearInterval(timer);
      unregister();
    });
  }

  of(modelId: Signal<string>): Signal<FactsState> {
    return computed(() => {
      // Without a connection nothing is on its way, so what never arrived is unknown.
      const missing = this.connection.isOffline() ? FAILED : LOADING;

      return this.states().get(modelId()) ?? missing;
    });
  }

  /** Call the result when the tile is gone. */
  watch(modelId: string): () => void {
    this.watched.set(modelId, (this.watched.get(modelId) ?? 0) + 1);
    this.ask(modelId);

    return () => {
      const count = (this.watched.get(modelId) ?? 1) - 1;

      if (count > 0) {
        this.watched.set(modelId, count);
      } else {
        this.watched.delete(modelId);
      }
    };
  }

  private ask(modelId: string): void {
    this.asked.add(modelId);

    if (this.isAsking) {
      return;
    }

    this.isAsking = true;
    queueMicrotask(() => {
      const ids = [...this.asked];

      this.asked.clear();
      this.isAsking = false;
      this.load(ids);
    });
  }

  private load(ids: string[]): void {
    for (let from = 0; from < ids.length; from += IDS_PER_REQUEST) {
      this.loadBatch(ids.slice(from, from + IDS_PER_REQUEST));
    }
  }

  private loadBatch(ids: string[]): void {
    const generation = this.generation;

    const request = this.api.get('/api/v1/catalogue/facts', { query: { model_ids: ids } });

    request.pipe(timeout(FACTS_ANSWER_WITHIN_MS)).subscribe({
      next: (answers) => {
        if (generation === this.generation) {
          this.store(answers.map((facts) => [facts.model_id, { state: 'ready', facts }]));
          this.keepGrams(answers);
        }
      },
      error: () => {
        if (generation !== this.generation) {
          return;
        }

        // What was known stays; only what never arrived becomes "Status unknown".
        const unknown = ids.filter((id) => this.states().get(id)?.state !== 'ready');

        this.store(unknown.map((id) => [id, { state: 'failed' }]));
      },
    });
  }

  private keepGrams(answers: ModelFacts[]): void {
    const totals = answers.flatMap((facts) => {
      if (facts.filament.state !== 'ready') {
        return [];
      }

      const grams = facts.filament.value?.grams;
      const total = grams?.is_complete ? (grams.known_g ?? null) : null;

      return [[facts.model_id, total] as const];
    });

    this.deviceCopy.rememberGrams(new Map(totals));
  }

  private store(entries: [string, FactsState][]): void {
    this.states.update((states) => new Map([...states, ...entries]));
  }
}
