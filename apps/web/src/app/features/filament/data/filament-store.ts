/**
 * The last answers of the Filament pages. They refresh while a page watches them, and stay when
 * the server can't be reached (D4, "Reading").
 */
import { Injectable, computed, effect, inject, signal, untracked } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { Polling, Poller } from '../../../core/data/poller';
import { keepFresh } from '../../../core/data/freshness';
import { createResource } from '../../../core/data/resource';
import { SessionCache } from '../../../core/data/session-cache';
import { Connection } from '../../../core/shell/connection';
import type { FilamentList, FilamentSlots, FilamentView } from './filament-types';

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

  /** A failed refresh keeps the rows, see `list.refreshFailed()` and `list.updatedAt()`. */
  readonly list = createResource<FilamentView, FilamentList>({
    params: () => this.view(),
    load: (view) => this.api.get('/api/v1/filament', { query: view }),
    keepPrevious: true,
  });

  private readonly everythingView = signal<FilamentView | undefined>(undefined);

  /** The same spools without the filters, asked for only while a filter is on. */
  readonly everything = createResource<FilamentView, FilamentList>({
    params: () => this.everythingView(),
    load: (view) => this.api.get('/api/v1/filament', { query: view }),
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
    inject(SessionCache).register(() => this.slotsAnswer.set(null));
  }

  /** Loads the list for this view until the caller is destroyed. Call in an injection context. */
  watchList(view: () => FilamentView): void {
    // What is kept from the last visit shows at once and is asked for again.
    untracked(() => this.list.reload());

    effect(() => {
      const wanted = view();

      untracked(() => this.view.set(wanted));
    });

    keepFresh(this.list, { everyMs: REFRESH_MS });

    effect(() => {
      if (this.connection.restored() > 0) {
        untracked(() => this.list.reload());
      }
    });
  }

  /** Call in an injection context, beside `watchList`; `undefined` while no filter is on. */
  watchEverything(view: () => FilamentView | undefined): void {
    effect(() => {
      const wanted = view();

      untracked(() => this.everythingView.set(wanted));
    });

    keepFresh(this.everything, { everyMs: REFRESH_MS });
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

  /** After a save: asks again for everything that is watched. */
  reload(): void {
    this.list.reload();
    this.everything.reload();
    this.slotsPoller()?.refresh();
  }
}
