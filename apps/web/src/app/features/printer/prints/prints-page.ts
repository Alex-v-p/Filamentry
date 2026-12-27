/** All prints: searching, filtering, sorting and totals, all of it in the address (J16). */
import { Component, computed, effect, inject, untracked } from '@angular/core';
import { RouterLink } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { keepFresh } from '../../../core/data/freshness';
import { createListResource } from '../../../core/data/list-resource';
import {
  choiceFilter,
  listFilter,
  oneFlag,
  pageFilter,
  textFilter,
  urlFilters,
} from '../../../core/data/url-filters';
import { Connection } from '../../../core/shell/connection';
import { SavedMessages } from '../../../shared/prints/result-form/saved-messages';
import {
  EmptyState,
  LoadContent,
  LoadEmpty,
  LoadNoResults,
  LoadSkeleton,
  LoadState,
  Status,
} from '../../../shared/ui/feedback';
import { FilamentDot } from '../../../shared/ui/filament/filament-dot';
import { SearchField } from '../../../shared/ui/forms/fields/search-field';
import { Icon } from '../../../shared/ui/icon/icon';
import { Pager } from '../../../shared/ui/lists';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { MenuEntry, Surfaces, openMenu } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { printerLinks } from '../printer-links';
import { NO_FILTERS, PrintFilterChoice, openPrintFilters } from './filter-prints';
import { PrintForms } from './print-forms';
import { PrintRow, dayText, durationText, rowResult, rowSource, rowUsed } from './print-words';

type Order = components['schemas']['PrintOrder'];

type OwnerResult = components['schemas']['OwnerResult'];

const PAGE_SIZE = 24;

const SORT_WORDS: Record<Order, string> = {
  newest: 'Newest',
  oldest: 'Oldest',
  longest: 'Longest',
  most_filament: 'Most filament',
};

const ORDERS = Object.keys(SORT_WORDS) as Order[];

const RESULT_LABELS: Record<string, string> = {
  good: 'Good',
  failed: 'Failed',
  cancelled: 'Cancelled',
  unknown: 'Unknown',
};

/** These two are only offered when there are such prints. */
const ONLY_WHEN_THERE = ['cancelled', 'unknown'];

function viewOf(row: PrintRow) {
  return {
    id: row.attempt_id,
    name: row.model_name ?? row.name ?? 'Unnamed print',
    parts: row.part_names.join(', ') || (row.model_id ? '' : 'Not linked'),
    picture: row.picture_file_id ? `/api/v1/library/files/${row.picture_file_id}/thumbnail` : null,
    isDemo: row.is_demo,
    day: dayText(row.end.ended_by ?? row.started_at),
    time: durationText(row.duration_s, row.duration_is_minimum),
    result: rowResult(row),
    source: rowSource(row),
    spools: row.spools,
    used: rowUsed(row),
  };
}

@Component({
  selector: 'app-prints-page',
  imports: [
    DemoMark,
    EmptyState,
    FilamentDot,
    Icon,
    LoadContent,
    LoadEmpty,
    LoadNoResults,
    LoadSkeleton,
    LoadState,
    Pager,
    RouterLink,
    SearchField,
    Status,
  ],
  host: { class: 'col g24' },
  template: `
    <div class="row g12 wrap">
      <h1 class="t1 grow" tabindex="-1">All prints</h1>

      @if (toConfirm()) {
        <a class="btn" [routerLink]="links.confirm">{{ toConfirm() }} to confirm</a>
      }

      <button
        type="button"
        class="btn"
        [attr.aria-disabled]="offline() || null"
        (click)="log($event)"
      >
        <app-icon name="plus" />
        Log a print
      </button>
    </div>

    <div class="col g12">
      <div class="row g8 wrap">
        <app-search-field
          class="w-80 max-md:w-full"
          label="Find a print, model or part"
          placeholder="Find a print, model or part"
          [value]="view().q"
          (searched)="search($event)"
        />

        <button type="button" class="btn" aria-haspopup="dialog" (click)="filter($event)">
          <app-icon name="filter" />
          Filter
        </button>

        <button type="button" class="btn quiet" aria-haspopup="menu" (click)="sort($event)">
          Sort: {{ sortWords() }}
          <app-icon name="down" [size]="15" />
        </button>

        @if (list.total() !== null) {
          <span class="m ml-auto">{{
            list.total() === 1 ? '1 print' : list.total() + ' prints'
          }}</span>
        }
      </div>

      @if (chips().length) {
        <div class="row g8 wrap">
          @for (chip of chips(); track chip.label) {
            <button
              type="button"
              class="chip"
              [attr.aria-label]="'Remove filter ' + chip.label"
              (click)="filters.set(chip.without)"
            >
              {{ chip.label }}
              <app-icon name="x" [size]="15" />
            </button>
          }

          <button type="button" class="btn sm quiet" (click)="clearFilters()">Clear all</button>
        </div>
      }
    </div>

    <app-load-state
      [resource]="list"
      [filtered]="filters.isFiltered()"
      failedTitle="Your prints didn’t load"
      safeText="Nothing is lost."
      what="Loading all prints"
      (loaded)="filters.rowsLoaded()"
      (stepFailed)="stepBack()"
    >
      <ng-template appLoadSkeleton>
        <div class="col g12" aria-hidden="true">
          <div class="skel h-16"></div>
          <div class="skel h-16"></div>
          <div class="skel h-16"></div>
        </div>
      </ng-template>

      <ng-template appLoadEmpty>
        <app-empty-state
          heading="No prints yet"
          text="They show up here when the printer starts one. You can also add a print by hand."
        />
      </ng-template>

      <ng-template appLoadNoResults>
        <app-empty-state heading="No prints match" text="Try another word or filter.">
          <button type="button" class="btn sm" (click)="filters.clear()">Clear filters</button>
        </app-empty-state>
      </ng-template>

      <ng-template appLoadContent>
        <ul class="panel">
          @for (row of rows(); track row.id) {
            <li
              class="border-line flex flex-wrap items-center gap-x-6 gap-y-2 border-b p-4 last:border-b-0"
            >
              <span class="tile grid h-12 w-16 flex-none place-items-center overflow-hidden">
                @if (row.picture; as picture) {
                  <img class="h-full w-full object-cover" alt="" loading="lazy" [src]="picture" />
                } @else {
                  <app-icon name="q" />
                }
              </span>

              <span class="min-w-48 flex-1">
                <a class="link" [routerLink]="links.print(row.id)">{{ row.name }}</a>
                <app-demo-mark class="ml-2" [demo]="row.isDemo" />
                <span class="s m block">{{ row.parts }}</span>
              </span>

              <span class="w-24">{{ row.day }}</span>
              <span class="w-32">{{ row.time }}</span>

              <span class="w-48">
                <app-status
                  [kind]="row.result.kind"
                  [icon]="row.result.icon"
                  [words]="row.result.words"
                />
                <span class="s m block">{{ row.source }}</span>
              </span>

              <span class="col g4 w-44">
                @for (spool of row.spools; track spool.spool_id) {
                  <span class="row g8">
                    <app-filament-dot [colour]="spool.colour_hex" />
                    <span
                      >{{ spool.label }} <span class="m">{{ spool.code }}</span></span
                    >
                  </span>
                } @empty {
                  <span class="m">Unknown</span>
                }
              </span>

              <span class="r w-28">{{ row.used }}</span>
            </li>
          }
        </ul>

        @if ((list.total() ?? 0) > pageSize) {
          <app-pager
            class="mt-4"
            noun="prints"
            [page]="view().page"
            [total]="list.total()!"
            [pageSize]="pageSize"
          />
        }
      </ng-template>
    </app-load-state>
  `,
})
export class PrintsPage {
  private readonly api = inject(ApiClient);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  private readonly connection = inject(Connection);

  private readonly forms = inject(PrintForms);

  private readonly messages = inject(SavedMessages);

  protected readonly links = printerLinks;

  protected readonly pageSize = PAGE_SIZE;

  protected readonly offline = computed(() => this.connection.isOffline());

  protected readonly filters = urlFilters({
    q: textFilter(),
    result: listFilter(),
    from: textFilter(),
    to: textFilter(),
    needs: oneFlag(),
    unlinked: oneFlag(),
    hand: oneFlag(),
    sort: { ...choiceFilter(ORDERS, 'newest'), isOrder: true },
    page: pageFilter(),
  });

  protected readonly view = this.filters.values;

  protected readonly list = createListResource({
    params: () => ({ ...this.view(), page: undefined }),
    page: () => this.view().page,
    pageSize: PAGE_SIZE,
    load: (view, { limit, offset }) =>
      this.api.get('/api/v1/printer/prints', {
        query: {
          text: view.q || undefined,
          result: view.result as OwnerResult[],
          first_day: view.from || undefined,
          last_day: view.to || undefined,
          needs_you: view.needs || undefined,
          without_model: view.unlinked || undefined,
          by_hand: view.hand || undefined,
          order: view.sort,
          limit,
          offset,
        },
      }),
  });

  /** The totals of the answer on screen: of everything, whatever is chosen. */
  private readonly totals = computed(
    () => (this.list.data() as components['schemas']['PrintsPage'] | undefined)?.totals,
  );

  protected readonly toConfirm = computed(() => this.totals()?.to_confirm ?? 0);

  protected readonly rows = computed(() => this.list.items().map(viewOf));

  protected readonly sortWords = computed(() => SORT_WORDS[this.view().sort]);

  protected readonly chips = computed(() => {
    const view = this.view();
    const chips: { label: string; without: Partial<PrintFilterChoice> }[] = view.result.map(
      (result) => ({
        label: RESULT_LABELS[result] ?? result,
        without: { result: view.result.filter((one) => one !== result) },
      }),
    );

    if (view.from) {
      chips.push({ label: `From ${dayText(`${view.from}T12:00:00Z`)}`, without: { from: '' } });
    }

    if (view.to) {
      chips.push({ label: `Until ${dayText(`${view.to}T12:00:00Z`)}`, without: { to: '' } });
    }

    if (view.needs) {
      chips.push({ label: 'Needs you', without: { needs: false } });
    }

    if (view.unlinked) {
      chips.push({ label: 'Without a model', without: { unlinked: false } });
    }

    if (view.hand) {
      chips.push({ label: 'Entered by you', without: { hand: false } });
    }

    return chips;
  });

  constructor() {
    keepFresh(this.list);

    effect(() => {
      const changes = this.forms.closed() + this.messages.revision();

      if (changes) {
        untracked(() => this.list.reload());
      }
    });
  }

  protected search(q: string): void {
    if (q !== this.view().q) {
      void this.filters.set({ q });
    }
  }

  protected clearFilters(): void {
    void this.filters.set(NO_FILTERS);
  }

  protected sort(event: Event): void {
    const entries: MenuEntry[] = ORDERS.map((order) => ({
      text: SORT_WORDS[order],
      chosen: order === this.view().sort,
      run: () => void this.filters.set({ sort: order }),
    }));

    openMenu(this.surfaces, {
      title: 'Sort prints',
      heading: 'Sort by',
      origin: event.currentTarget as HTMLElement,
      entries,
    });
  }

  protected async filter(event: Event): Promise<void> {
    const view = this.view();
    const totals = this.totals();
    const results = Object.entries(RESULT_LABELS)
      .map(([value, label]) => ({
        value,
        label,
        count: totals?.results[value] ?? 0,
      }))
      .filter(
        (one) =>
          !ONLY_WHEN_THERE.includes(one.value) || one.count > 0 || view.result.includes(one.value),
      );

    const chosen = await openPrintFilters(this.surfaces, event.currentTarget as HTMLElement, {
      choice: {
        result: view.result,
        from: view.from,
        to: view.to,
        needs: view.needs,
        unlinked: view.unlinked,
        hand: view.hand,
      },
      results,
      counts: {
        needs: totals?.needs_you ?? 0,
        unlinked: totals?.without_model ?? 0,
        hand: totals?.by_hand ?? 0,
      },
    });

    if (chosen) {
      void this.filters.set(chosen);
    }
  }

  protected log(event: Event): void {
    if (!this.offline()) {
      void this.forms.open({ use: 'log' }, event.currentTarget as HTMLElement);
    }
  }

  /** A page, filter or sort that didn't load: back to the rows still shown. */
  protected stepBack(): void {
    const again = this.filters.undoStep();

    this.toasts.error('The list didn’t change.', {
      action: again ? { label: 'Try again', run: again } : undefined,
    });
  }
}
