import {
  Component,
  DestroyRef,
  computed,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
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
import { effectWords, reasonWords, rowDetail, rowName } from './start-words';

type StartNowView = components['schemas']['StartNowView'];

type PageView = components['schemas']['PageView'];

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

  protected readonly planner = plannerLinks.plan;

  protected readonly modelLink = plannerLinks.model;

  protected readonly when = createWhen();

  protected readonly name = rowName;

  protected readonly detail = rowDetail;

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

  /** The planner page knows in which slot the spools of the plan are. */
  private readonly page = createResource<string, PageView>({
    params: () => 'page',
    load: () => this.api.get('/api/v1/planner/page'),
  });

  protected readonly loaded = computed(() =>
    (this.page.data()?.spools ?? [])
      .filter((spool) => spool.slot !== null)
      .sort((first, second) => first.slot! - second.slot!),
  );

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

    const timer = setInterval(() => {
      if (!this.start.busy()) {
        this.start.reload();
        this.page.reload();
      }
    }, REFRESH_MS);

    inject(DestroyRef).onDestroy(() => clearInterval(timer));
  }

  protected showMore(): void {
    this.limit.update((count) => count + PAGE);
  }

  /** A time before now means tomorrow, and then the page says so. */
  protected isTomorrow(view: StartNowView): boolean {
    const today = localMoment(Date.now()).day;

    return localMoment(Date.parse(view.back_at)).day > today;
  }
}
