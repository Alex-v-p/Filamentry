/**
 * The last answers of the Filament pages. They refresh while a page watches them, and stay when
 * the server can't be reached (D4, "Reading").
 */
import {
  Injectable,
  WritableSignal,
  computed,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { tap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { Polling, Poller } from '../../../core/data/poller';
import { keepFresh } from '../../../core/data/freshness';
import { Resource, createResource } from '../../../core/data/resource';
import { SessionCache } from '../../../core/data/session-cache';
import { Connection } from '../../../core/shell/connection';
import type { FilamentList, FilamentSlots, FilamentView } from './filament-types';
import { LoadedList, hasAllRows } from './local-list';

export const REFRESH_MS = 30_000;

export const SLOT_IN_USE_REFRESH_MS = 5_000;

interface SlotsAnswer {
  data: FilamentSlots;

  /** Milliseconds since 1970, for "In use at 18:16" without a connection. */
  receivedAt: number;
}

@Injectable({ providedIn: 'root' })
export class FilamentStore {
  private readonly api = inject(ApiClient);

  private readonly connection = inject(Connection);

  private readonly view = signal<FilamentView | undefined>(undefined);

  /** The question behind each answer of `list`. */
  private readonly questions = new WeakMap<FilamentList, FilamentView>();

  /** The latest answer to each question that held every row, newest last. */
  private readonly complete = new Map<string, LoadedList>();

  /** A failed refresh keeps the rows, see `list.refreshFailed()` and `list.updatedAt()`. */
  readonly list = createResource<FilamentView, FilamentList>({
    params: () => this.view(),
    load: (view) =>
      this.api
        .get('/api/v1/filament', { query: view })
        .pipe(tap((list) => this.remember(view, list))),
    keepPrevious: true,
  });

  private readonly everythingView = signal<FilamentView | undefined>(undefined);

  /** The same spools without the filters, asked for only while a filter is on. */
  readonly everything = createResource<FilamentView, FilamentList>({
    params: () => this.everythingView(),
    load: (view) =>
      this.api
        .get('/api/v1/filament', { query: view })
        .pipe(tap((list) => this.remember(view, list))),
    keepPrevious: true,
  });

  private readonly slotsAnswer = signal<SlotsAnswer | null>(null);

  readonly slots = computed(() => this.slotsAnswer()?.data);

  readonly slotsReceivedAt = computed(() => this.slotsAnswer()?.receivedAt ?? null);

  private readonly slotsPoller = signal<Poller<FilamentSlots> | null>(null);

  /** Why the latest request for the slots failed; null after a good one. */
  readonly slotsProblem = computed(() => this.slotsPoller()?.problem() ?? null);

  private readonly isSlotInUse = computed(() => {
    const slots = this.slots();

    return !!slots && [...slots.slots, slots.holder].some((slot) => slot.in_use);
  });

  constructor() {
    inject(SessionCache).register(() => {
      this.slotsAnswer.set(null);
      this.complete.clear();
    });
  }

  /**
   * What an answer of `list` was asked with. The rows of an earlier question stay while the next
   * one loads, so the address alone doesn't say what is on screen.
   */
  questionOf(list: FilamentList): FilamentView | undefined {
    return this.questions.get(list);
  }

  /** Every answer that held all rows of its question, newest last (see `localList`). */
  loadedLists(): LoadedList[] {
    return [...this.complete.values()];
  }

  /** Loads the list for this view until the caller is destroyed. Call in an injection context. */
  watchList(view: () => FilamentView): void {
    this.watch(this.list, this.view, view);
  }

  /** Call in an injection context, beside `watchList`; `undefined` while no filter is on. */
  watchEverything(view: () => FilamentView | undefined): void {
    this.watch(this.everything, this.everythingView, view);
  }

  /** Reads the slots until the caller is destroyed. Call in an injection context. */
  watchSlots(): void {
    const poller = inject(Polling).watch<FilamentSlots>('filament-slots', {
      load: () => this.api.get('/api/v1/filament/slots'),
      intervalMs: REFRESH_MS,
      onData: (data) => this.slotsAnswer.set({ data, receivedAt: Date.now() }),
    });

    this.slotsPoller.set(poller);
    poller.refresh();

    effect((onCleanup) => {
      if (!this.isSlotInUse()) {
        return;
      }

      const timer = setInterval(() => poller.refresh(), SLOT_IN_USE_REFRESH_MS);

      onCleanup(() => clearInterval(timer));
    });
  }

  /**
   * After a save: asks again for everything that is watched. Answers from before it no longer say
   * what there is, also those of questions that nobody watches now.
   */
  reload(): void {
    this.complete.clear();
    this.list.reload();
    this.everything.reload();
    this.slotsPoller()?.refresh();
  }

  private remember(view: FilamentView, list: FilamentList): void {
    const key = JSON.stringify(view);

    this.questions.set(list, view);
    this.complete.delete(key);

    if (hasAllRows(list)) {
      this.complete.set(key, { question: view, list, receivedAt: Date.now() });
    }
  }

  private watch(
    resource: Resource<FilamentList>,
    asked: WritableSignal<FilamentView | undefined>,
    view: () => FilamentView | undefined,
  ): void {
    // What is kept from the last visit shows at once and is asked for again.
    untracked(() => resource.reload());

    effect(() => {
      const wanted = view();

      untracked(() => asked.set(wanted));
    });

    keepFresh(resource, { everyMs: REFRESH_MS });

    effect(() => {
      if (this.connection.restored() > 0) {
        untracked(() => resource.reload());
      }
    });
  }
}
