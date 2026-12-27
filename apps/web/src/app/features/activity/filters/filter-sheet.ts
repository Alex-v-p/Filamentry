/** The phone's sheet with every filter (board F14); it applies with its button only. */
import { Component, computed, inject, signal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Chip } from '../../../shared/ui/button/chip';
import { injectLocalNow } from '../../../shared/ui/forms/fields/local-now';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOpener,
  SurfaceOther,
  SurfaceRef,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import {
  ACTORS,
  ActivityQuery,
  ActivityView,
  PERIODS,
  Period,
  RESULTS,
  TOPICS,
  queryOf,
} from '../data/activity-address';
import type { DaysAnswer } from '../data/activity-types';
import {
  ACTOR_NAMES,
  PERIOD_NAMES,
  RESULT_NAMES,
  TOPIC_NAMES,
  chosenDates,
  entriesWord,
} from '../data/filter-words';
import { chooseDates } from './date-choice';

type ListName = 'who' | 'about' | 'result';

@Component({
  selector: 'app-activity-filter-sheet',
  imports: [Chip, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame titleFirst>
      <fieldset class="col g8">
        <legend class="b">When</legend>

        <div class="row g8 wrap">
          @for (period of periods; track period) {
            <button appChip [on]="isPeriod(period)" (click)="choosePeriod(period)">
              {{ periodNames[period] }}
            </button>
          }

          <button appChip [on]="!!dates()" (click)="pickDates($event)">
            {{ dates() || 'Choose dates' }}
          </button>
        </div>
      </fieldset>

      @for (group of groups; track group.name) {
        <fieldset class="col g8">
          <legend class="b">{{ group.title }}</legend>

          <div class="row g8 wrap">
            @for (choice of group.choices; track choice.value) {
              <button
                appChip
                [on]="isChosen(group.name, choice.value)"
                (click)="toggle(group.name, choice.value)"
              >
                {{ choice.name }}
              </button>
            }
          </div>
        </fieldset>
      }

      <button surfaceOther type="button" class="btn quiet" (click)="clear()">Clear all</button>

      <button surfaceMain type="button" class="btn pri" (click)="surface.close(draft())">
        {{ showWords() }}
      </button>
    </app-surface-frame>
  `,
})
export class FilterSheet {
  protected readonly surface = injectSurface<ActivityView, ActivityView>();

  protected readonly draft = signal(this.surface.data);

  protected readonly periods = PERIODS;

  protected readonly periodNames = PERIOD_NAMES;

  protected readonly groups = [
    {
      name: 'who' as const,
      title: 'Who',
      choices: ACTORS.map((value) => ({ value, name: ACTOR_NAMES[value] })),
    },
    {
      name: 'about' as const,
      title: 'About',
      choices: TOPICS.map((value) => ({ value, name: TOPIC_NAMES[value] })),
    },
    {
      name: 'result' as const,
      title: 'Result',
      choices: RESULTS.map((value) => ({ value, name: RESULT_NAMES[value] })),
    },
  ];

  private readonly api = inject(ApiClient);

  private readonly surfaces = inject(Surfaces);

  private readonly now = injectLocalNow();

  private readonly counts = createResource<ActivityQuery, DaysAnswer>({
    params: () => queryOf(this.draft(), this.now().day),
    load: (query) => this.api.get('/api/v1/activity/days', { query }),
  });

  protected readonly dates = computed(() => chosenDates(this.draft(), this.now().day));

  protected readonly showWords = computed(() => {
    const total = this.counts.data()?.totals.total;

    return total === undefined ? 'Show entries' : `Show ${entriesWord(total)}`;
  });

  protected isPeriod(period: Period): boolean {
    const { when, from, to } = this.draft();

    return when === period && !from && !to;
  }

  protected choosePeriod(when: Period): void {
    this.draft.update((draft) => ({ ...draft, when, from: '', to: '' }));
  }

  protected async pickDates(event: Event): Promise<void> {
    const { from, to } = this.draft();
    const chosen = await chooseDates(
      this.surfaces,
      event.currentTarget as HTMLElement,
      this.now().day,
      from && to ? { from, to } : null,
    );

    if (chosen) {
      this.draft.update((draft) => ({
        ...draft,
        when: '',
        from: chosen.range?.from ?? '',
        to: chosen.range?.to ?? '',
      }));
    }
  }

  protected isChosen(name: ListName, value: string): boolean {
    return (this.draft()[name] as readonly string[]).includes(value);
  }

  protected toggle(name: ListName, value: string): void {
    const chosen = this.draft()[name] as readonly string[];
    const next = chosen.includes(value)
      ? chosen.filter((one) => one !== value)
      : [...chosen, value];

    this.draft.update((draft) => ({ ...draft, [name]: next }));
  }

  protected clear(): void {
    this.draft.update((draft) => ({
      ...draft,
      when: '',
      from: '',
      to: '',
      who: [],
      about: [],
      result: [],
    }));
  }
}

export function openFilterSheet(
  surfaces: SurfaceOpener,
  origin: HTMLElement,
  view: ActivityView,
): SurfaceRef<ActivityView> {
  return surfaces.open<FilterSheet, ActivityView, ActivityView>(FilterSheet, {
    kind: 'popover',
    title: 'Filter activity',
    origin,
    data: view,
  });
}
