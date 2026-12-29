/** The Alerts page (boards C1, C7, C9 to C14, C39 to C42). Order and counts are the server's. */
import {
  Component,
  DestroyRef,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  effect,
  inject,
  linkedSignal,
  signal,
  untracked,
} from '@angular/core';
import { ActivatedRoute, RouterLink } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import { keepFresh } from '../../../core/data/freshness';
import { createResource } from '../../../core/data/resource';
import { urlFilters } from '../../../core/data/url-filters';
import { localDay } from '../../../core/format/instant';
import { AlertSnapshotMarks } from '../../../core/shell/alert-snapshot-marks';
import { Connection } from '../../../core/shell/connection';
import { ShellSearch } from '../../../core/shell/shell-search';
import { ALERT_COUNT } from '../../../core/shell/shell-sources';
import { Button } from '../../../shared/ui/button/button';
import {
  EmptyState,
  LoadContent,
  LoadEmpty,
  LoadSkeleton,
  LoadState,
} from '../../../shared/ui/feedback';
import { SearchField } from '../../../shared/ui/forms/fields/search-field';
import { Icon } from '../../../shared/ui/icon/icon';
import { Pager, SelectionBar, createSelection } from '../../../shared/ui/lists';
import { MenuEntry, PhoneForm, Surfaces, openMenu } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { openChoices } from '../../activity/filters/choice-popover';
import { chooseDates } from '../../activity/filters/date-choice';
import { AlertActions, MOST_ROWS, Shown as SentAlert } from '../data/alert-actions';
import { alertLinks } from '../data/alert-links';
import type { AlertKind, InboxPage as InboxAnswer, InboxRow } from '../data/alert-types';
import {
  ALERT_KINDS,
  When,
  inboxQuery,
  inboxSpec,
  isNormalView,
  searchWords,
} from '../data/inbox-address';
import { openAlertDrawer } from '../details/alert-drawer';
import { KIND_WORDS } from '../text/alert-text';
import { AlertRow } from './alert-row';
import { countLine, kindChip, whenChip } from './filter-words';
import { Shown, holdNewRows } from './held-rows';
import { LargeAlert } from './large-alert';
import { WatchedColumn } from './watched-column';

const PAGE_SIZE = 24;

const REFRESH_MS = 30_000;

@Component({
  selector: 'app-inbox-page',
  imports: [
    AlertRow,
    Button,
    EmptyState,
    Icon,
    LargeAlert,
    LoadContent,
    LoadEmpty,
    LoadSkeleton,
    LoadState,
    Pager,
    RouterLink,
    SearchField,
    SelectionBar,
    WatchedColumn,
  ],
  host: { class: 'col g16' },
  template: `
    <div class="row g12 wrap">
      <div class="grow">
        <h1 class="t1" tabindex="-1" [class.sr]="isPhone()">Alerts</h1>

        @if (list()?.to_look_at_count; as count) {
          <p class="m">{{ count }} to check</p>
        }
      </div>

      @if (isNormal() && list()) {
        <span class="row g8 wrap">
          @if (offline() || list()?.new_count === 0) {
            <span class="s m" id="inbox-seen-reason">
              {{ offline() ? 'Needs a connection' : 'You have seen them all.' }}
            </span>
          }

          <button
            #markAll
            appButton
            class="min-h-11"
            [saving]="marks.saving()"
            [unavailable]="offline() || list()?.new_count === 0"
            reasonId="inbox-seen-reason"
            (click)="markAllSeen(markAll)"
          >
            Mark all as seen
          </button>
        </span>
      }
    </div>

    <!-- On a phone the field shows once the magnifier of the title bar has focused it. -->
    <app-search-field
      class="w-80 max-md:w-full"
      label="Search alerts"
      placeholder="Search alerts"
      [class.sr]="isPhone() && !searchOpen()"
      [value]="view().q"
      (searched)="search($event)"
      (focusin)="searchOpen.set(true)"
      (focusout)="searchOpen.set(view().q !== '')"
    />

    @if (selection.selecting()) {
      <app-selection-bar
        label="Selected alerts"
        [selection]="selection"
        (actions)="selectionActions($event)"
      >
        <button type="button" class="btn sm" (click)="markSelected(false)">Mark as new</button>

        <button type="button" class="btn sm" (click)="markSelected(true)">Mark as seen</button>
      </app-selection-bar>
    } @else {
      <div class="row g8 wrap">
        <div class="seg" role="group" aria-label="Which alerts">
          <button type="button" [attr.aria-pressed]="!view().look" (click)="look(false)">
            All {{ list()?.all_count }}
          </button>

          <button type="button" [attr.aria-pressed]="view().look" (click)="look(true)">
            To check {{ list()?.to_look_at_count }}
          </button>
        </div>

        <button type="button" class="btn" aria-haspopup="dialog" (click)="pickKinds($event)">
          {{ kindWords() }}
          <app-icon name="down" [size]="15" />
        </button>

        <button type="button" class="btn" aria-haspopup="menu" (click)="pickWhen($event)">
          {{ whenWords() }}
          <app-icon name="down" [size]="15" />
        </button>

        @if (!isNormal()) {
          <button type="button" class="btn sm quiet" (click)="clearFilters()">Clear filters</button>

          <button type="button" class="btn sm ml-auto" (click)="selection.start()">Select</button>
        }
      </div>
    }

    <div class="grid gap-6 min-[1100px]:grid-cols-[minmax(0,1fr)_320px] items-start">
      <app-load-state
        [resource]="inbox"
        failedTitle="Alerts didn’t load"
        safeText="Saved alerts are safe. Check the printer yourself until this works again."
        what="Loading alerts"
        (loaded)="filters.rowsLoaded()"
        (stepFailed)="stepBack()"
      >
        <ng-template appLoadSkeleton>
          <div class="col g12" aria-hidden="true">
            <div class="skel h-40"></div>
            <div class="skel h-20"></div>
            <div class="skel h-20"></div>
          </div>
        </ng-template>

        <ng-template appLoadEmpty>
          <app-empty-state
            heading="No alerts"
            text="Filamentry tells you here when a print may be going wrong, when contact is lost, or when a print is done."
          >
            <a class="btn sm" [routerLink]="links.settings">Choose which alerts you get</a>
          </app-empty-state>
        </ng-template>

        <ng-template appLoadContent>
          @if (list(); as data) {
            <div class="col g16">
              @if (data.failures_while_muted; as failures) {
                <p class="note warn row g8">
                  <app-icon name="bell" />
                  <span class="grow b">
                    {{ failures }} {{ failures === 1 ? 'failure' : 'failures' }} while muted
                  </span>
                  <button type="button" class="btn sm" (click)="showFailures()">Show</button>
                </p>
              }

              @if (shown()!.waiting; as waiting) {
                <button type="button" class="btn sm self-start" role="status" (click)="showNew()">
                  {{ waiting }} new {{ waiting === 1 ? 'alert' : 'alerts' }}
                </button>
              }

              @if (!isNormal() && data.items.length) {
                <p class="m" role="status">{{ countWords() }}</p>
              }

              @if (large(); as row) {
                <app-large-alert [row]="row" (details)="openDetails(row, $event)" />
              }

              @for (group of groups(); track group.heading) {
                <section class="col g8">
                  @if (group.heading) {
                    <h2 class="t3">{{ group.heading }}</h2>

                    @if (group.note) {
                      <p class="s m">{{ group.note }}</p>
                    }
                  }

                  <ul class="panel">
                    @for (row of group.rows; track row.id) {
                      <li class="contents">
                        <app-alert-row
                          [row]="row"
                          [showsDay]="!data.has_groups"
                          [selecting]="selection.selecting()"
                          [selected]="selection.ids().has(row.id)"
                          (ticked)="tick(row.id, $event)"
                          (details)="openDetails(row, $event)"
                        />
                      </li>
                    }
                  </ul>
                </section>
              }

              @if (!data.items.length) {
                @if (isNormal() && !view().look) {
                  <app-empty-state heading="No alerts today" text="Earlier alerts are still here.">
                    <button type="button" class="btn sm" (click)="showEarlier()">
                      Show earlier alerts
                    </button>
                  </app-empty-state>
                } @else if (words()) {
                  <app-empty-state
                    [heading]="'No alerts match “' + words() + '”'"
                    text="Try another word or filter."
                  >
                    <button type="button" class="btn sm" (click)="search('')">Clear search</button>

                    <button type="button" class="btn sm" (click)="clearFilters()">
                      Clear filters
                    </button>
                  </app-empty-state>
                } @else {
                  <app-empty-state
                    heading="No alerts match these filters"
                    text="Try another filter."
                  >
                    <button type="button" class="btn sm" (click)="clearFilters()">
                      Clear filters
                    </button>
                  </app-empty-state>
                }
              } @else if (data.has_groups) {
                <div class="row g8 wrap">
                  @if (data.total > data.items.length && limit() < mostRows) {
                    <button type="button" class="btn sm" (click)="showMore()">Show 24 more</button>
                  }

                  <button type="button" class="btn sm quiet" (click)="showEarlier()">
                    Show earlier alerts
                  </button>
                </div>
              } @else {
                @if (data.total > pageSize) {
                  <app-pager
                    noun="alerts"
                    [page]="view().page"
                    [total]="data.total"
                    [pageSize]="pageSize"
                  />
                }

                <p class="s m">
                  Alerts stay as long as the print they belong to, or as long as the printer when
                  there was no print.
                </p>
              }
            </div>
          }
        </ng-template>
      </app-load-state>

      <app-watched-column />
    </div>

    <a class="link min-[1100px]:hidden" [routerLink]="links.settings">Which alerts you get</a>
  `,
})
export class InboxPage {
  private readonly api = inject(ApiClient);

  private readonly actions = inject(AlertActions);

  protected readonly marks = inject(AlertSnapshotMarks);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  private readonly connection = inject(Connection);

  private readonly injector = inject(Injector);

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  protected readonly links = alertLinks;

  protected readonly pageSize = PAGE_SIZE;

  protected readonly mostRows = MOST_ROWS;

  protected readonly isPhone = inject(PhoneForm).isPhone;

  protected readonly offline = computed(() => this.connection.isOffline());

  protected readonly filters = urlFilters(inboxSpec);

  protected readonly view = this.filters.values;

  protected readonly isNormal = computed(() => isNormalView(this.view()));

  protected readonly words = computed(() => searchWords(this.view()));

  protected readonly searchOpen = signal(false);

  /** "Show 24 more" on the normal view; another list starts again. */
  protected readonly limit = linkedSignal({
    source: () => this.isNormal(),
    computation: () => PAGE_SIZE,
  });

  protected readonly inbox = createResource({
    params: () => ({
      view: this.view(),
      limit: this.limit(),
    }),
    load: ({ view, limit }) =>
      this.api.get('/api/v1/inbox', {
        query: this.isNormal()
          ? inboxQuery(view, limit, 0)
          : inboxQuery(view, PAGE_SIZE, (view.page - 1) * PAGE_SIZE),
      }),
    isEmpty: (page) => !page.has_any,
    keepPrevious: true,
  });

  /** How often "1 new alert" was pressed. */
  private readonly taken = signal(0);

  private drawerOpen = false;

  private readonly ticked = new Map<string, SentAlert>();

  protected readonly shown = linkedSignal<
    { page: InboxAnswer | undefined; taken: number },
    Shown | undefined
  >({
    source: () => ({ page: this.inbox.data(), taken: this.taken() }),
    computation: ({ page, taken }, previous) => {
      if (!page) {
        return undefined;
      }

      return untracked(() => {
        const isAsked = previous !== undefined && previous.source.taken !== taken;
        const isBusy =
          !isAsked && (window.scrollY > 8 || this.drawerOpen || this.selection.selecting());

        // "Show 24 more" asks for another list, whose older rows are not news.
        const key = JSON.stringify([this.view(), this.limit()]);

        return holdNewRows(previous?.value, key, page, isBusy);
      });
    },
  });

  protected readonly list = computed(() => this.shown()?.page);

  protected readonly selection = createSelection({
    query: () => JSON.stringify({ ...this.view(), page: undefined }),
  });

  protected readonly large = computed(() => {
    const data = this.list();

    return data?.has_groups ? data.items.find((row) => row.group === 'large') : undefined;
  });

  protected readonly groups = computed(() => {
    const data = this.list();

    if (!data?.items.length) {
      return [];
    }

    if (!data.has_groups) {
      return [{ heading: '', note: '', rows: data.items }];
    }

    const also = data.items.filter((row) => row.group === 'also');

    return [
      {
        heading: also.every((row) => row.is_today) ? 'Also today' : 'Also',
        note: '',
        rows: also,
      },
      {
        heading: 'Closed',
        note: 'Kept so you can see what happened',
        rows: data.items.filter((row) => row.group === 'closed'),
      },
    ].filter((group) => group.rows.length);
  });

  protected readonly kindWords = computed(() => kindChip(this.view()));

  protected readonly whenWords = computed(() => whenChip(this.view()));

  protected readonly countWords = computed(() => {
    const data = this.list()!;

    return countLine(this.view(), data.total, data.period_total);
  });

  constructor() {
    keepFresh(this.inbox, { everyMs: REFRESH_MS });
    this.reloadOnChanges();
    this.connectPhoneSearch();
    this.openLinkedDetails();
  }

  protected search(q: string): void {
    if (q !== this.view().q) {
      void this.filters.set({ q });
    }
  }

  protected look(look: boolean): void {
    void this.filters.set({ look });
  }

  protected clearFilters(): void {
    void this.filters.set({ look: false, kind: [], when: 'today', from: '', to: '', q: '' });
  }

  protected showEarlier(): void {
    void this.filters.set({ when: '30d', from: '', to: '' });
  }

  protected showFailures(): void {
    void this.filters.set({ kind: ['printer_failure'], when: 'all', from: '', to: '' });
  }

  protected showMore(): void {
    this.limit.update((limit) => Math.min(limit + PAGE_SIZE, MOST_ROWS));
  }

  protected showNew(): void {
    this.taken.update((taken) => taken + 1);
  }

  protected pickKinds(event: Event): void {
    const counts = computed(() =>
      Object.fromEntries((this.list()?.kind_counts ?? []).map((one) => [one.kind, one.count])),
    );
    const chosen = computed(() => this.view().kind);
    // Folders only have alerts of their own once one happened.
    const kinds = ALERT_KINDS.filter(
      (kind) => kind !== 'folders' || (counts()[kind] ?? 0) > 0 || chosen().includes(kind),
    );

    openChoices(this.surfaces, event.currentTarget as HTMLElement, {
      title: 'Kind',
      choices: kinds.map((kind) => ({ value: kind, name: KIND_WORDS[kind].name })),
      chosen,
      counts,
      apply: (values) => void this.filters.set({ kind: values as AlertKind[] }),
    });
  }

  protected pickWhen(event: Event): void {
    const origin = event.currentTarget as HTMLElement;
    const view = this.view();
    const choose = (when: When) => () => void this.filters.set({ when, from: '', to: '' });
    const periods: [When, string][] = [
      ['today', 'Today'],
      ['7d', 'Last 7 days'],
      ['30d', 'Last 30 days'],
      ['all', 'All'],
    ];
    const entries: MenuEntry[] = periods.map(([when, text]) => ({
      text,
      chosen: !view.from && !view.to && view.when === when,
      run: choose(when),
    }));

    entries.push('separator', { text: 'Choose dates', run: () => void this.pickDates(origin) });
    openMenu(this.surfaces, { title: 'When', origin, entries });
  }

  private async pickDates(origin: HTMLElement): Promise<void> {
    const { from, to } = this.view();
    const today = localDay(new Date().toISOString())!;
    const chosen = await chooseDates(
      this.surfaces,
      origin,
      today,
      from && to ? { from, to } : null,
    );

    if (chosen) {
      void this.filters.set({
        from: chosen.range?.from ?? '',
        to: chosen.range?.to ?? '',
        when: 'today',
      });
    }
  }

  protected tick(id: string, isRange: boolean): void {
    const rows = this.list()?.items ?? [];

    for (const known of this.ticked.keys()) {
      if (!this.selection.ids().has(known)) {
        this.ticked.delete(known);
      }
    }

    this.selection.toggle(
      id,
      rows.map((row) => row.id),
      isRange,
    );

    // Kept per tick, so that rows of other pages are marked too.
    for (const row of rows) {
      if (this.selection.ids().has(row.id) && !this.ticked.has(row.id)) {
        this.ticked.set(row.id, { id: row.id, periods: row.periods });
      }
    }
  }

  protected markSelected(seen: boolean): void {
    const items = [...this.selection.ids()].flatMap((id) => this.ticked.get(id) ?? []);

    this.actions.mark(items, seen);
    this.selection.end();
  }

  protected selectionActions(origin: HTMLElement): void {
    openMenu(this.surfaces, {
      title: 'Actions',
      origin,
      entries: [
        { text: 'Mark as seen', run: () => this.markSelected(true) },
        { text: 'Mark as new', run: () => this.markSelected(false) },
      ],
    });
  }

  protected markAllSeen(origin: HTMLElement): void {
    const asOf = this.list()?.as_of;

    if (asOf) {
      this.marks.mark(asOf, origin, () => this.inbox.reload());
    }
  }

  protected openDetails(row: InboxRow, origin: HTMLElement): void {
    this.openDrawer(row.id, row.title, origin);
  }

  private openDrawer(id: string, title: string, origin?: HTMLElement): void {
    this.drawerOpen = true;
    void openAlertDrawer(this.surfaces, id, title, origin).closed.then(
      () => (this.drawerOpen = false),
    );
  }

  /** A step whose list didn't load: back to the rows still shown. */
  protected stepBack(): void {
    const again = this.filters.undoStep();

    this.toasts.error('The list didn’t change.', {
      action: again ? { label: 'Try again', run: again } : undefined,
    });
  }

  /** After a save, and at once when the number on the bell changes. */
  private reloadOnChanges(): void {
    const count = inject(ALERT_COUNT).count;
    let last: string | null = null;

    effect(() => {
      const now = `${this.actions.revision()} ${count()}`;

      if (last !== null && last !== now) {
        untracked(() => this.inbox.reload());
      }

      last = now;
    });
  }

  /** The magnifier of the phone's title bar focuses the page's field. */
  private connectPhoneSearch(): void {
    const shellSearch = inject(ShellSearch);
    const destroyed = inject(DestroyRef);

    afterNextRender(() => {
      const field = this.element.querySelector<HTMLInputElement>('app-search-field input');

      if (field && this.isPhone()) {
        destroyed.onDestroy(shellSearch.register(field));
      }
    });
  }

  /** `?details=` opens the drawer, also after a reload. */
  private openLinkedDetails(): void {
    const id = inject(ActivatedRoute).snapshot.queryParamMap.get('details');

    if (id) {
      afterNextRender(() => this.openDrawer(id, 'Alert'), { injector: this.injector });
    }
  }
}
