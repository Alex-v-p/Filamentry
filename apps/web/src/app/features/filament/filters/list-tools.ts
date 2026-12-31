/** The search, chips or filter, sort, Select and Print labels above the list (A12, H13). */
import { Component, computed, inject, input, output } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Connection, OFFLINE_REASON_ID } from '../../../core/shell/connection';
import { Viewport } from '../../../core/shell/viewport';
import { SearchField } from '../../../shared/ui/forms/fields/search-field';
import { Icon } from '../../../shared/ui/icon/icon';
import { MovesFocusOn, Surfaces } from '../../../shared/ui/surface';
import { filamentLinks } from '../data/filament-links';
import type { FilamentList, ShownList } from '../data/filament-types';
import { ListView, isNarrowed, withoutFilters } from '../data/list-address';
import { openFilterPopover } from './filter-popover';
import { appliedFilters, filterButtonText } from './filter-words';
import { SORT_WORDS, openSortMenu } from './sort-choices';

/** From this many spools "Filter" takes the place of the chips. */
export const FILTER_FROM_SPOOLS = 10;

@Component({
  selector: 'app-list-tools',
  imports: [Icon, MovesFocusOn, RouterLink, SearchField],
  host: { class: 'col g12' },
  template: `
    <div class="row g8 wrap">
      @if (viewport.isPhone()) {
        <h2 class="t2 grow">All spools</h2>

        <button type="button" class="btn sm quiet" aria-haspopup="menu" (click)="sort($event)">
          Sort
          <app-icon name="down" [size]="15" />
        </button>

        <button
          type="button"
          class="btn sm quiet"
          data-select-spools
          appMovesFocusOn="[data-selected-bar]"
          (click)="selectRequested.emit()"
        >
          Select
        </button>

        <app-search-field
          class="w-full"
          label="Find a spool or code"
          placeholder="Find a spool or code"
          [value]="view().q"
          (searched)="search($event)"
          (keydown.enter)="pressEnter($event)"
        />
      } @else {
        <h2 class="t2 grow">All spools</h2>

        <app-search-field
          class="w-60"
          label="Find a spool or code"
          placeholder="Find a spool or code"
          [value]="view().q"
          (searched)="search($event)"
          (keydown.enter)="pressEnter($event)"
        />
      }

      @if (hasFilter()) {
        <button
          type="button"
          class="chip"
          aria-haspopup="dialog"
          [attr.aria-pressed]="applied().length > 0"
          (click)="filter($event)"
        >
          {{ filterText() }}
        </button>
      }

      @if (!viewport.isPhone()) {
        <button type="button" class="chip" aria-haspopup="menu" (click)="sort($event)">
          {{ hasFilter() ? 'Sort: ' + sortWords() : 'Sort' }}
          <app-icon name="down" [size]="15" />
        </button>

        <button
          type="button"
          class="chip"
          data-select-spools
          appMovesFocusOn="[data-selected-bar]"
          (click)="selectRequested.emit()"
        >
          Select
        </button>

        <a
          class="chip"
          [routerLink]="connection.isOffline() ? null : links.labels().path"
          [attr.tabindex]="connection.isOffline() ? 0 : null"
          [attr.aria-disabled]="connection.isOffline() || null"
          [attr.aria-describedby]="connection.isOffline() ? offlineReason : null"
        >
          Print labels
        </a>
      }
    </div>

    @if (!hasFilter()) {
      <div class="scroll row g8" [class.wrap]="!viewport.isPhone()">
        <button type="button" class="chip" [attr.aria-pressed]="isAll()" (click)="chooseAll()">
          All {{ counts().everything }}
        </button>

        @for (material of counts().materials; track material.value) {
          <button
            type="button"
            class="chip"
            [attr.aria-pressed]="isMaterial(material.value)"
            (click)="chooseMaterial(material.value)"
          >
            {{ material.value }} {{ material.count }}
          </button>
        }

        <button
          type="button"
          class="chip"
          [attr.aria-pressed]="view().needs"
          (click)="chooseNeeds()"
        >
          Needs weighing {{ counts().needs_weighing }}
        </button>
      </div>
    }

    @if (removable().length) {
      <div class="row g8 wrap">
        <!-- "data-row": when a chip goes, the focus moves to the next one. -->
        @for (one of removable(); track one.label) {
          <button
            type="button"
            class="chip"
            data-row
            appMovesFocusOn
            [attr.aria-label]="'Remove filter ' + one.label"
            (click)="changed.emit(one.without)"
          >
            {{ one.label }}
            <app-icon name="x" [size]="15" />
          </button>
        }

        <button type="button" class="btn sm quiet" appMovesFocusOn (click)="clearAll()">
          Clear all
        </button>
      </div>
    }
  `,
})
export class ListTools {
  readonly view = input.required<ListView>();

  readonly list = input.required<ShownList>();

  /** The choices for the chips: without the chip that is on. */
  readonly counts = input.required<FilamentList['choices']>();

  readonly changed = output<ListView>();

  // Not "select": an output with the name of a browser event hears that event too.
  readonly selectRequested = output<void>();

  /** Enter in the search field, which opens the only result. */
  readonly enter = output<string>();

  protected readonly viewport = inject(Viewport);

  protected readonly connection = inject(Connection);

  private readonly surfaces = inject(Surfaces);

  protected readonly links = filamentLinks;

  protected readonly offlineReason = OFFLINE_REASON_ID;

  protected readonly hasFilter = computed(() => this.list().spools_in_use >= FILTER_FROM_SPOOLS);

  protected readonly applied = computed(() => appliedFilters(this.view()));

  /** In the chip form the chips show material and "Needs weighing" themselves. */
  protected readonly removable = computed(() => {
    const view = this.view();
    const shownByChips = !this.hasFilter() && this.isOneChip();

    return shownByChips ? [] : this.applied();
  });

  protected readonly filterText = computed(() => {
    const list = this.list();
    const onlySamples = isNarrowed(this.view()) && list.matching === 0 && list.matching_samples > 0;

    if (onlySamples) {
      const noun = list.matching_samples === 1 ? 'spool' : 'spools';

      return `Show ${list.matching_samples} sample ${noun}`;
    }

    return filterButtonText(this.view());
  });

  protected readonly sortWords = computed(() => SORT_WORDS[this.view().sort]);

  protected readonly isAll = computed(
    () => !this.view().needs && this.view().material.length === 0,
  );

  protected isMaterial(material: string): boolean {
    const { material: chosen, needs } = this.view();

    return !needs && chosen.length === 1 && chosen[0] === material;
  }

  protected chooseAll(): void {
    this.changed.emit({ ...this.view(), material: [], needs: false });
  }

  protected chooseMaterial(material: string): void {
    this.changed.emit({ ...this.view(), material: [material], needs: false });
  }

  protected chooseNeeds(): void {
    this.changed.emit({ ...this.view(), material: [], needs: true });
  }

  protected search(q: string): void {
    if (q !== this.view().q) {
      this.changed.emit({ ...this.view(), q });
    }
  }

  protected pressEnter(event: Event): void {
    this.enter.emit((event.target as HTMLInputElement).value);
  }

  protected clearAll(): void {
    this.changed.emit({ ...withoutFilters(this.view()), q: this.view().q });
  }

  protected sort(event: Event): void {
    openSortMenu(this.surfaces, event.currentTarget as HTMLElement, this.view().sort, (sort) =>
      this.changed.emit({ ...this.view(), sort }),
    );
  }

  protected async filter(event: Event): Promise<void> {
    const origin = event.currentTarget as HTMLElement;
    const chosen = await openFilterPopover(this.surfaces, origin, this.view()).closed;

    if (chosen) {
      this.changed.emit(chosen);
    }
  }

  private isOneChip(): boolean {
    const view = this.view();
    const others = view.colour.length > 0 || view.free !== null || view.loaded;

    return !others && view.material.length + (view.needs ? 1 : 0) <= 1;
  }
}
