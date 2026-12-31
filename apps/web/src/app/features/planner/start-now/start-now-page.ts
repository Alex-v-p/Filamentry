import { Component, DestroyRef, computed, effect, inject, signal, untracked } from '@angular/core';
import { FormField, form } from '@angular/forms/signals';
import { RouterLink } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { createResource } from '../../../core/data/resource';
import { urlFilters } from '../../../core/data/url-filters';
import { Viewport } from '../../../core/shell/viewport';
import { Button } from '../../../shared/ui/button/button';
import { LoadContent, LoadSkeleton, LoadState, SkeletonRows } from '../../../shared/ui/feedback';
import { TimeField, localMoment } from '../../../shared/ui/forms';
import { startNowAddress } from '../data/planner-address';
import { plannerLinks } from '../data/planner-links';
import { createWhen, durationText, gramsWords } from '../rules/plan-words';
import { PlannerClock } from '../rules/planner-clock';
import { effectWords, reasonWords, rowDetail, rowMarks, rowName } from './start-words';

type StartNowView = components['schemas']['StartNowView'];

type PageView = components['schemas']['PageView'];

type FilamentSlots = components['schemas']['FilamentSlots'];

/** A place of the printer as it is now; `spool` is null when it is empty or unknown. */
interface LoadedSlot {
  channel: number | null;
  content: components['schemas']['SlotContent'];
  spool: { id: string; label: string } | null;
  free_g: string | null;
}

const PAGE = 10;

const REFRESH_MS = 60_000;

/** What fits until you are back (boards K22 and K23). Nothing here starts a print. */
@Component({
  selector: 'app-planner-start-now-page',
  imports: [
    Button,
    FormField,
    LoadContent,
    LoadSkeleton,
    LoadState,
    RouterLink,
    SkeletonRows,
    TimeField,
  ],
  templateUrl: './start-now-page.html',
  host: { class: 'block' },
})
export class StartNowPage {
  private readonly api = inject(ApiClient);

  protected readonly viewport = inject(Viewport);

  private readonly address = urlFilters(startNowAddress);

  private readonly plannerClock = inject(PlannerClock);

  protected readonly planner = plannerLinks.plan;

  protected readonly modelLink = plannerLinks.model;

  protected readonly when = createWhen();

  protected readonly name = rowName;

  protected readonly detail = rowDetail;

  protected readonly marks = rowMarks;

  protected readonly effectOf = effectWords;

  protected readonly reasonOf = reasonWords;

  protected readonly duration = durationText;

  protected readonly grams = gramsWords;

  private readonly limit = signal(PAGE);

  protected readonly start = createResource<{ back: string; limit: number }, StartNowView>({
    params: () => ({ back: this.address.values().back, limit: this.limit() }),
    load: ({ back, limit }) =>
      this.api.get('/api/v1/planner/start-now', { query: { back: back || undefined, limit } }),
    keepPrevious: true,
  });

  /** How much of the plan's spools is free, and the planner's clock. */
  private readonly page = createResource<string, PageView>({
    params: () => 'page',
    load: () => this.api.get('/api/v1/planner/page'),
  });

  /** What is in the printer now; the plan only says where a spool is going to be. */
  private readonly slots = createResource<string, FilamentSlots>({
    params: () => 'slots',
    load: () => this.api.get('/api/v1/filament/slots'),
  });

  /** The slots that hold a spool of the plan, and the empty and unknown ones. */
  protected readonly loaded = computed<LoadedSlot[]>(() => {
    const planned = new Map(
      (this.page.data()?.spools ?? []).map((one) => [one.spool.spool_id, one.free_g]),
    );

    return (this.slots.data()?.slots ?? [])
      .filter((slot) => slot.slot_kind === 'feeder')
      .filter((slot) => slot.spool === null || planned.has(slot.spool.id))
      .map((slot) => ({
        channel: slot.channel,
        content: slot.content,
        spool: slot.spool,
        free_g: slot.spool === null ? null : (planned.get(slot.spool.id) ?? null),
      }));
  });

  private readonly backModel = signal<{ time: string | null }>({ time: null });

  protected readonly back = form(this.backModel);

  constructor() {
    // Shows what the server counts with, until the owner types another time.
    effect(() => {
      const answered = this.start.data()?.back_at;

      if (answered && !untracked(this.address.values).back) {
        untracked(() => this.backModel.set({ time: localMoment(Date.parse(answered)).time }));
      }
    });

    effect(() => {
      const fromAddress = this.address.values().back;

      if (fromAddress) {
        untracked(() => this.backModel.set({ time: fromAddress }));
      }
    });

    effect(() => {
      const time = this.backModel().time;
      const shown = untracked(() => this.start.data()?.back_at);

      // A typed time that differs from the one that is answered.
      if (time && shown && this.back.time().dirty()) {
        untracked(() => void this.address.set({ back: time }));
      }
    });

    effect(() => {
      const now = this.page.data()?.now;

      if (now) {
        untracked(() => this.plannerClock.observe(now));
      }
    });

    const timer = setInterval(() => {
      if (!this.start.busy()) {
        this.start.reload();
        this.page.reload();
        this.slots.reload();
      }
    }, REFRESH_MS);

    inject(DestroyRef).onDestroy(() => clearInterval(timer));
  }

  protected showMore(): void {
    this.limit.update((count) => count + PAGE);
  }

  /** A time before now means tomorrow, and then the page says so. */
  protected isTomorrow(view: StartNowView): boolean {
    const today = localMoment(this.plannerClock.now()).day;

    return localMoment(Date.parse(view.back_at)).day > today;
  }
}
