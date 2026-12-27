/** The search and the filters over the list, the chips of the phone included. */
import { Component, computed, inject, input, output } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Viewport } from '../../../core/shell/viewport';
import { injectLocalNow } from '../../../shared/ui/forms/fields/local-now';
import { Icon } from '../../../shared/ui/icon/icon';
import { FilterChip } from '../../../shared/ui/lists/filter-chip';
import { ToggleChip } from '../../../shared/ui/lists/toggle-chip';
import { MenuEntry, Surfaces, openMenu } from '../../../shared/ui/surface';
import {
  ACTORS,
  ActivityView,
  PERIODS,
  Period,
  RESULTS,
  TOPICS,
  isFiltered,
  queryOf,
} from '../data/activity-address';
import type { ActorType, KnownItem, Result, Topic } from '../data/activity-types';
import {
  ACTOR_NAMES,
  PERIOD_NAMES,
  RESULT_NAMES,
  TOPIC_NAMES,
  chipValues,
  chosenDates,
} from '../data/filter-words';
import { ActivitySearch } from './activity-search';
import { openChoices } from './choice-popover';
import { chooseDates } from './date-choice';
import { openFilterSheet } from './filter-sheet';

@Component({
  selector: 'app-activity-filter-bar',
  imports: [ActivitySearch, FilterChip, Icon, ToggleChip],
  host: { class: 'row g8 wrap' },
  template: `
    <app-activity-search
      class="w-full min-[900px]:w-90"
      [words]="view().q"
      (searched)="changed.emit({ q: $event })"
      (itemChosen)="chooseItem($event)"
    />

    @if (viewport.isPhone()) {
      <button type="button" class="chip" aria-haspopup="dialog" (click)="openSheet($event)">
        <app-icon name="filter" [size]="15" />
        Filters
      </button>

      <app-toggle-chip
        label="Failed"
        [on]="view().result.includes('failed')"
        (onChange)="toggleResult('failed', $event)"
      />

      <app-toggle-chip
        label="Waiting for you"
        [on]="view().result.includes('proposed')"
        (onChange)="toggleResult('proposed', $event)"
      />

      <app-toggle-chip label="AI" [on]="view().who.includes('ai')" (onChange)="toggleAi($event)" />
    } @else {
      <app-filter-chip
        label="Any time"
        [values]="whenValues()"
        (open)="openWhen($event)"
        (remove)="changed.emit({ when: '', from: '', to: '' })"
      />

      <app-filter-chip
        label="Who"
        [values]="whoValues()"
        (open)="openWho($event)"
        (remove)="changed.emit({ who: [] })"
      />

      <app-filter-chip
        label="About"
        [values]="aboutValues()"
        (open)="openAbout($event)"
        (remove)="changed.emit({ about: [] })"
      />

      <app-filter-chip
        label="Result"
        [values]="resultValues()"
        (open)="openResult($event)"
        (remove)="changed.emit({ result: [] })"
      />
    }

    @if (view().item) {
      <app-filter-chip
        label="One item"
        [values]="[itemName() || 'One item']"
        (remove)="changed.emit({ item: '' })"
      />
    }

    @if (!viewport.isPhone() && isNarrowed()) {
      <button type="button" class="btn sm quiet" (click)="cleared.emit()">Clear all</button>
    }
  `,
})
export class ActivityFilterBar {
  readonly view = input.required<ActivityView>();

  readonly itemName = input.required<string>();

  readonly changed = output<Partial<ActivityView>>();

  readonly cleared = output<void>();

  protected readonly viewport = inject(Viewport);

  private readonly api = inject(ApiClient);

  private readonly surfaces = inject(Surfaces);

  private readonly now = injectLocalNow();

  protected readonly isNarrowed = computed(() => isFiltered(this.view()));

  protected readonly whenValues = computed(() => {
    const { when } = this.view();
    const text = when ? PERIOD_NAMES[when] : chosenDates(this.view(), this.now().day);

    return text ? [text] : [];
  });

  protected readonly whoValues = computed(() =>
    chipValues(this.view().who.map((actor) => ACTOR_NAMES[actor])),
  );

  protected readonly aboutValues = computed(() =>
    chipValues(this.view().about.map((topic) => TOPIC_NAMES[topic])),
  );

  protected readonly resultValues = computed(() =>
    chipValues(this.view().result.map((result) => RESULT_NAMES[result])),
  );

  private readonly actorCounts = createResource({
    params: () => queryOf(this.view(), this.now().day),
    load: (query) => this.api.get('/api/v1/activity/choices', { query }),
    keepPrevious: true,
  });

  private readonly counts = computed(() => {
    const answer = this.actorCounts.data();

    return answer
      ? Object.fromEntries(answer.actor_types.map((one) => [one.actor_type, one.count]))
      : null;
  });

  protected chooseItem(item: KnownItem): void {
    this.changed.emit({ item: item.id, q: '' });
  }

  protected toggleResult(result: Result, isOn: boolean): void {
    const others = this.view().result.filter((one) => one !== result);

    this.changed.emit({ result: isOn ? [...others, result] : others });
  }

  protected toggleAi(isOn: boolean): void {
    const others = this.view().who.filter((one) => one !== 'ai');

    this.changed.emit({ who: isOn ? [...others, 'ai'] : others });
  }

  protected openWhen(origin: HTMLElement): void {
    const { when, from, to } = this.view();
    const periods: MenuEntry[] = PERIODS.map((period: Period) => ({
      text: PERIOD_NAMES[period],
      chosen: when === period && !from && !to,
      run: () => this.changed.emit({ when: period, from: '', to: '' }),
    }));
    const dates: MenuEntry = {
      text: 'Choose dates',
      icon: 'plan',
      run: () => void this.pickDates(origin),
    };

    openMenu(this.surfaces, { title: 'When', origin, entries: [...periods, 'separator', dates] });
  }

  protected openWho(origin: HTMLElement): void {
    openChoices(this.surfaces, origin, {
      title: 'Who',
      choices: ACTORS.map((value) => ({ value, name: ACTOR_NAMES[value] })),
      chosen: computed(() => this.view().who),
      counts: this.counts,
      apply: (who) => this.changed.emit({ who: who as ActorType[] }),
    });
  }

  protected openAbout(origin: HTMLElement): void {
    openChoices(this.surfaces, origin, {
      title: 'About',
      choices: TOPICS.map((value) => ({ value, name: TOPIC_NAMES[value] })),
      chosen: computed(() => this.view().about),
      apply: (about) => this.changed.emit({ about: about as Topic[] }),
    });
  }

  protected openResult(origin: HTMLElement): void {
    openChoices(this.surfaces, origin, {
      title: 'Result',
      choices: RESULTS.map((value) => ({ value, name: RESULT_NAMES[value] })),
      chosen: computed(() => this.view().result),
      apply: (result) => this.changed.emit({ result: result as Result[] }),
    });
  }

  protected openSheet(event: Event): void {
    const origin = event.currentTarget as HTMLElement;

    void openFilterSheet(this.surfaces, origin, this.view()).closed.then((view) => {
      if (view) {
        this.changed.emit(view);
      }
    });
  }

  private async pickDates(origin: HTMLElement): Promise<void> {
    const { from, to } = this.view();
    const range = from && to ? { from, to } : null;
    const chosen = await chooseDates(this.surfaces, origin, this.now().day, range);

    if (chosen) {
      this.changed.emit({
        when: '',
        from: chosen.range?.from ?? '',
        to: chosen.range?.to ?? '',
      });
    }
  }
}
