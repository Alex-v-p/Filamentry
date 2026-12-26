/** "All spools": the tools, the list itself and what is said above and under it (A12 to H39). */
import {
  Component,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  effect,
  inject,
  input,
  linkedSignal,
  output,
  untracked,
} from '@angular/core';
import { NgTemplateOutlet } from '@angular/common';
import { RouterLink } from '@angular/router';

import { DemoState } from '../../../core/demo/demo-state';
import { Connection, OFFLINE_REASON_ID } from '../../../core/shell/connection';
import { Viewport } from '../../../core/shell/viewport';
import { Selection, ShowMore } from '../../../shared/ui/lists';
import { filamentLinks } from '../data/filament-links';
import type { FilamentList, ShownList, SpoolRef } from '../data/filament-types';
import { SpoolRow, heldRows } from '../data/held-rows';
import { ListView, SHOWN_STEP, isNarrowed, withoutFilters } from '../data/list-address';
import { SampleClock } from '../data/sample-clock';
import { ListTools } from '../filters/list-tools';
import { UsedUp } from '../forms/used-up';
import { SelectedBar } from '../select/selected-bar';
import { NoMatch, NoneInUse } from '../states/list-states';
import { UsedUpToggle } from '../used-up/used-up-toggle';
import { totalSentences, underListSentences } from './list-sentences';
import { rowView } from './row-view';
import { SpoolPhoneRows } from './spool-phone-rows';
import { SpoolTable } from './spool-table';

interface HeldSource {
  key: string;

  answer: readonly SpoolRow[];

  everything: readonly SpoolRow[];
}

@Component({
  selector: 'app-spool-list',
  imports: [
    ListTools,
    NoMatch,
    NoneInUse,
    NgTemplateOutlet,
    RouterLink,
    SelectedBar,
    ShowMore,
    SpoolPhoneRows,
    SpoolTable,
    UsedUpToggle,
  ],
  host: { class: 'col g16' },
  template: `
    @if (selection().selecting()) {
      <h2 class="t2">All spools</h2>

      <app-selected-bar
        [selected]="selected()"
        (used)="markUsedUp()"
        (cancelled)="selection().end()"
      />
    } @else {
      <app-list-tools
        [view]="view()"
        [list]="list()"
        [counts]="counts()"
        (changed)="viewChanged.emit($event)"
        (selectRequested)="selection().start()"
        (enter)="enter.emit($event)"
      />
    }

    @if (narrowed()) {
      <div role="status">
        @for (sentence of totals(); track $index) {
          <span class="s m">{{ sentence }} </span>
        }
      </div>
    }

    @if (!rows().length) {
      <!-- Spools in use but no rows: nothing matched, also while the cleared list still loads. -->
      @if (narrowed() || list().spools_in_use) {
        <app-no-match (cleared)="clearAll()" />
      } @else {
        <app-none-in-use [isOffline]="connection.isOffline()" />
      }
    }

    @if (rows().length || usedUp().length) {
      @if (viewport.isPhone()) {
        <app-spool-phone-rows
          [rows]="shownRows()"
          [usedUp]="usedUp()"
          [selection]="selection()"
          [more]="moreAmongRows() ? showMoreButton : null"
          (useAgain)="useAgain($event)"
        />
      } @else {
        <app-spool-table
          [rows]="shownRows()"
          [usedUp]="usedUp()"
          [selection]="selection()"
          [more]="moreAmongRows() ? showMoreButton : null"
          (useAgain)="useAgain($event)"
        />
      }
    }

    <ng-template #showMoreButton>
      <app-show-more
        noun="spools"
        [shown]="shownRows().length"
        [total]="rows().length"
        (more)="showMore()"
      />
    </ng-template>

    @if (!moreAmongRows()) {
      <ng-container [ngTemplateOutlet]="showMoreButton" />
    }

    @if (list().used_up_count; as usedUpCount) {
      <app-used-up-toggle
        class="self-start"
        [count]="usedUpCount"
        [isShown]="view().usedup"
        (toggled)="viewChanged.emit({ ...view(), usedup: !view().usedup })"
      />
    }

    @for (sentence of sentences(); track $index) {
      <p class="s m">{{ sentence }}</p>
    }

    @if (withoutSamples(); as line) {
      <p class="s m">{{ line }}</p>
    }

    @if (viewport.isPhone() && !selection().selecting()) {
      <a
        class="btn"
        [routerLink]="connection.isOffline() ? null : labelsPath"
        [attr.tabindex]="connection.isOffline() ? 0 : null"
        [attr.aria-disabled]="connection.isOffline() || null"
        [attr.aria-describedby]="connection.isOffline() ? offlineReason : null"
      >
        Print labels
      </a>
    }
  `,
})
export class SpoolList {
  readonly list = input.required<ShownList>();

  /** The same spools without the filters, while a filter is on. */
  readonly everything = input<FilamentList>();

  readonly view = input.required<ListView>();

  /** Names the question that `list` answers: with the same one, order and rows stay. */
  readonly answeredKey = input.required<string>();

  readonly shown = input.required<number>();

  readonly selection = input.required<Selection>();

  /** Without a connection, when the slots were read; else null. */
  readonly offlineSince = input<number | null>(null);

  readonly viewChanged = output<ListView>();

  readonly shownChanged = output<number>();

  readonly enter = output<string>();

  protected readonly connection = inject(Connection);

  protected readonly viewport = inject(Viewport);

  private readonly used = inject(UsedUp);

  private readonly demo = inject(DemoState);

  private readonly sampleClock = inject(SampleClock);

  private readonly injector = inject(Injector);

  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  /** The first row that "Show 24 more" brings, until it is there. */
  private focusWhenShown: string | null = null;

  protected readonly step = SHOWN_STEP;

  protected readonly offlineReason = OFFLINE_REASON_ID;

  protected readonly labelsPath = filamentLinks.labels().path;

  protected readonly narrowed = computed(() => isNarrowed(this.view()));

  private readonly held = linkedSignal<HeldSource, { key: string; rows: SpoolRow[] }>({
    source: () => ({
      key: this.answeredKey(),
      answer: this.list().items,
      everything: this.narrowed() ? (this.everything()?.items ?? []) : [],
    }),
    computation: ({ key, answer, everything }, previous) => {
      const before = previous?.value.key === key ? previous.value.rows : [];
      const ids = before.map((row) => row.spool.id);

      return { key, rows: heldRows(ids, answer, everything) };
    },
  });

  readonly rows = computed(() => this.held().rows);

  protected readonly shownRows = computed(() => {
    const fullDates = this.demo.usesFullDates();

    return this.rows()
      .slice(0, this.shown())
      .map((row) =>
        rowView(row, {
          nowMs: this.sampleClock.nowFor(row.spool.is_demo, row.last_weighing?.measured_at),
          fullDates: row.spool.is_demo && fullDates,
          offlineSince: this.offlineSince(),
        }),
      );
  });

  protected readonly usedUp = computed(() => (this.view().usedup ? this.list().used_up : []));

  /** Used up spools follow the whole list, so the button for the rest of it comes first. */
  protected readonly moreAmongRows = computed(
    () => this.usedUp().length > 0 && this.shownRows().length < this.rows().length,
  );

  protected readonly selected = computed(() =>
    this.rows().filter((row) => this.selection().ids().has(row.spool.id)),
  );

  protected readonly counts = computed(() => {
    const everything = this.narrowed() ? this.everything() : undefined;
    const isChip = this.view().needs || this.view().material.length > 0;

    return isChip && everything ? everything.choices : this.list().choices;
  });

  protected readonly totals = computed(() => totalSentences(this.list()));

  protected readonly sentences = computed(() =>
    underListSentences(this.list().in_the_way, this.offlineSince()),
  );

  protected readonly withoutSamples = computed(() => {
    const { counts_own_only, sample_spools } = this.list();

    if (!counts_own_only || !sample_spools) {
      return null;
    }

    return `without ${sample_spools} sample ${sample_spools === 1 ? 'spool' : 'spools'}`;
  });

  constructor() {
    effect(() => {
      this.shownRows();

      untracked(() => this.focusNewRow());
    });
  }

  protected showMore(): void {
    this.focusWhenShown = this.rows()[this.shownRows().length]?.spool.id ?? null;
    this.shownChanged.emit(this.shown() + this.step);
  }

  /** The focus goes to the first new row, once the address has let it in. */
  private focusNewRow(): void {
    const id = this.focusWhenShown;

    if (!id || !this.shownRows().some((view) => view.row.spool.id === id)) {
      return;
    }

    this.focusWhenShown = null;
    afterNextRender(() => this.host.querySelector<HTMLElement>(`[data-spool="${id}"]`)?.focus(), {
      injector: this.injector,
    });
  }

  protected clearAll(): void {
    this.viewChanged.emit(withoutFilters(this.view()));
  }

  protected async markUsedUp(): Promise<void> {
    const spools = this.selected().map((row) => row.spool);
    const isSaved = await this.used.mark(spools);

    if (isSaved) {
      this.selection().finishAction(
        [],
        spools.map((spool) => spool.id),
      );
    }
  }

  protected useAgain(spool: SpoolRef): void {
    void this.used.useAgain(spool);
  }
}
