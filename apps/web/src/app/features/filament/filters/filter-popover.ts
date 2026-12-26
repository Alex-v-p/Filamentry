/** The filters of a list from 10 spools (H15.1); a sheet on a phone. */
import { Component, DestroyRef, computed, inject, linkedSignal, signal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Connection } from '../../../core/shell/connection';
import { CheckboxField } from '../../../shared/ui/forms/fields/checkbox-field';
import { GramsField } from '../../../shared/ui/forms/fields/grams-field';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  SurfaceRef,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { FilamentStore } from '../data/filament-store';
import type { FilamentList, FilamentView, ShownList } from '../data/filament-types';
import { ListView, serverView, viewFromQuery, withoutFilters } from '../data/list-address';
import { isUnreachable, localList } from '../data/local-list';
import { showText, tickText } from './filter-words';

const COUNT_AFTER_MS = 250;

@Component({
  selector: 'app-filament-filters',
  imports: [CheckboxField, GramsField, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      @if (answer(); as answer) {
        <fieldset class="col g4">
          <legend class="b">Material</legend>

          @for (choice of answer.choices.materials; track choice.value) {
            <app-checkbox-field
              [label]="choice.value + ' ' + choice.count"
              [checked]="draft().material.includes(choice.value)"
              (checkedChange)="tick('material', choice.value, $event)"
            />
          }
        </fieldset>

        <fieldset class="col g4">
          <legend class="b">Colour</legend>

          @for (choice of answer.choices.colours; track choice.value) {
            <app-checkbox-field
              [label]="choice.value + ' ' + choice.count"
              [checked]="draft().colour.includes(choice.value)"
              (checkedChange)="tick('colour', choice.value, $event)"
            />
          }
        </fieldset>

        <app-grams-field
          label="At least this much free"
          hint="Spools with an unknown amount are left out"
          [value]="draft().free"
          (valueChange)="change({ free: $event })"
        />

        <app-checkbox-field
          label="Needs weighing"
          [hint]="tickText(answer.choices.needs_weighing)"
          [disabled]="!draft().needs && answer.choices.needs_weighing === 0"
          [checked]="draft().needs"
          (checkedChange)="change({ needs: $event })"
        />

        <app-checkbox-field
          label="Loaded in the printer"
          [hint]="tickText(answer.choices.loaded)"
          [disabled]="!draft().loaded && answer.choices.loaded === 0"
          [checked]="draft().loaded"
          (checkedChange)="change({ loaded: $event })"
        />

        <app-checkbox-field
          label="Also show used up"
          [hint]="answer.used_up_count === null ? '' : tickText(answer.used_up_count)"
          [disabled]="!draft().usedup && answer.used_up_count === 0"
          [checked]="draft().usedup"
          (checkedChange)="change({ usedup: $event })"
        />
      }

      <button surfaceOther type="button" class="btn" (click)="clear()">Clear</button>

      <button surfaceMain type="button" class="btn pri" (click)="apply()">
        {{ showText(draft(), countedAnswer()) }}
      </button>
    </app-surface-frame>
  `,
})
export class FilterPopover {
  private readonly surface = injectSurface<ListView, ListView>();

  private readonly api = inject(ApiClient);

  private readonly connection = inject(Connection);

  private readonly store = inject(FilamentStore);

  protected readonly showText = showText;

  protected readonly tickText = tickText;

  protected readonly draft = signal<ListView>(this.surface.data);

  /** The draft once the owner stopped ticking for a moment; the first one counts at once. */
  private readonly counted = linkedSignal(() => serverView(this.surface.data));

  protected readonly counts = createResource<FilamentView, FilamentList>({
    params: () => this.counted(),
    load: (view) => this.api.get('/api/v1/filament', { query: view }),
    keepPrevious: true,
  });

  /** Without the server, the counts out of the rows that were loaded before. */
  private readonly local = computed(() => {
    if (!isUnreachable(this.connection.isOffline(), this.counts.problem())) {
      return null;
    }

    // No count depends on showing the used up spools, whose rows may never have been loaded.
    const view = { ...viewFromQuery(this.counted()), usedup: false };

    return localList(view, this.store.loadedLists())?.list ?? null;
  });

  protected readonly answer = computed<ShownList | undefined>(
    () => this.local() ?? this.counts.data(),
  );

  /** The answer that the button may give a number from. */
  protected readonly countedAnswer = computed(
    () => this.local() ?? (this.counts.problem() ? undefined : this.counts.data()),
  );

  private timer: ReturnType<typeof setTimeout> | undefined;

  constructor() {
    inject(DestroyRef).onDestroy(() => clearTimeout(this.timer));
  }

  protected tick(filter: 'material' | 'colour', value: string, isTicked: boolean): void {
    const others = this.draft()[filter].filter((one) => one !== value);

    this.change({ [filter]: isTicked ? [...others, value] : others });
  }

  protected change(changes: Partial<ListView>): void {
    this.draft.update((draft) => ({ ...draft, ...changes }));
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.counted.set(serverView(this.draft())), COUNT_AFTER_MS);
  }

  /** All filters off; the popover stays open. */
  protected clear(): void {
    this.change({ ...withoutFilters(this.draft()), q: this.draft().q, usedup: false });
  }

  protected apply(): void {
    this.surface.close(this.draft());
  }
}

/** `closed` gives the filters to apply, or nothing when the choices were dropped. */
export function openFilterPopover(
  surfaces: Surfaces,
  origin: HTMLElement,
  view: ListView,
): SurfaceRef<ListView> {
  return surfaces.open<FilterPopover, ListView, ListView>(FilterPopover, {
    kind: 'popover',
    title: 'Filter spools',
    origin,
    data: view,
  });
}
