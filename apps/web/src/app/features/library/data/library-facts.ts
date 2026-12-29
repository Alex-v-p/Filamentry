/**
 * What fills in on the tiles after the list: prints, plan, filament and files. Every tile asks
 * for its own model; the questions go out together, and again every 30 s while the tile is there
 * and the page is visible (D1, "Freshness").
 */
import { DOCUMENT } from '@angular/common';
import { DestroyRef, Injectable, Signal, computed, inject, signal } from '@angular/core';
import { finalize, timeout } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { SessionCache } from '../../../core/data/session-cache';
import { Connection } from '../../../core/shell/connection';
import { DeviceCopy } from './device-copy';
import type { ModelFacts } from './library-types';
import { KeptTile, factsAsOf, withAnswer } from './tile-facts';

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

  /** What arrived since the app was opened, for when the server is gone. */
  private readonly lastKnown = new Map<string, KeptTile>();

  /** How many tiles show each model. */
  private readonly watched = new Map<string, number>();

  private readonly visibility = new Map<Element, (nearby: boolean) => void>();

  private readonly observer =
    typeof IntersectionObserver === 'undefined'
      ? null
      : new IntersectionObserver(
          (entries) => {
            for (const entry of entries) {
              this.visibility.get(entry.target)?.(entry.isIntersecting);
            }
          },
          { rootMargin: '400px' },
        );

  private readonly asked = new Set<string>();

  private readonly inFlight = new Set<string>();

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
      this.lastKnown.clear();
      this.inFlight.clear();
      this.states.set(new Map());
    });

    inject(DestroyRef).onDestroy(() => {
      clearInterval(timer);
      this.observer?.disconnect();
      unregister();
    });
  }

  of(modelId: Signal<string>): Signal<FactsState> {
    return computed(() => {
      const state = this.states().get(modelId());

      if (!this.connection.isOffline()) {
        return state ?? LOADING;
      }

      // Nothing is on its way: what is known and no older than the banner says, else unknown.
      const known = this.known(modelId());

      if (!known) {
        return FAILED;
      }

      const bannerMs = this.connection.loadedAt() ?? 0;

      return { state: 'ready', facts: factsAsOf(known, bannerMs) };
    });
  }

  private known(modelId: string): KeptTile | undefined {
    return this.lastKnown.get(modelId) ?? this.deviceCopy.library()?.tiles?.[modelId];
  }

  /** Refresh a tile while it is near the viewport. Call the result when the tile is gone. */
  watch(modelId: string, element: Element): () => void {
    const observer = this.observer;

    if (!observer) {
      return this.watchNearby(modelId);
    }

    let stop: (() => void) | null = null;
    this.visibility.set(element, (nearby) => {
      if (nearby) {
        stop ??= this.watchNearby(modelId);
      } else {
        stop?.();
        stop = null;
      }
    });
    observer.observe(element);

    return () => {
      observer.unobserve(element);
      this.visibility.delete(element);
      stop?.();
    };
  }

  private watchNearby(modelId: string): () => void {
    const watchers = this.watched.get(modelId) ?? 0;
    this.watched.set(modelId, watchers + 1);

    if (watchers === 0) {
      this.ask(modelId);
    }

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
      const ids = [...this.asked].filter((id) => this.watched.has(id));

      this.asked.clear();
      this.isAsking = false;
      this.load(ids);
    });
  }

  private load(ids: string[]): void {
    const available = ids.filter((id) => !this.inFlight.has(id));

    for (let from = 0; from < available.length; from += IDS_PER_REQUEST) {
      this.loadBatch(available.slice(from, from + IDS_PER_REQUEST));
    }
  }

  private loadBatch(ids: string[]): void {
    const generation = this.generation;

    for (const id of ids) {
      this.inFlight.add(id);
    }

    const request = this.api.get('/api/v1/catalogue/facts', { query: { model_ids: ids } });

    request
      .pipe(
        timeout(FACTS_ANSWER_WITHIN_MS),
        finalize(() => {
          if (generation === this.generation) {
            for (const id of ids) {
              this.inFlight.delete(id);
            }
          }
        }),
      )
      .subscribe({
        next: (answers) => {
          if (generation === this.generation) {
            const arrivedMs = Date.now();

            for (const facts of answers) {
              const earlier = this.known(facts.model_id);

              this.lastKnown.set(facts.model_id, withAnswer(earlier, facts, arrivedMs));
            }

            this.store(answers.map((facts) => [facts.model_id, { state: 'ready', facts }]));
            this.deviceCopy.rememberFacts(answers);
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

  private store(entries: [string, FactsState][]): void {
    this.states.update((states) => new Map([...states, ...entries]));
  }
}
