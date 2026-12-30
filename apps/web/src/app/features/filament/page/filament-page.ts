/** The Filament page: slots and all spools (A12, A15). */
import {
  Component,
  DestroyRef,
  computed,
  effect,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { Router, RouterLink, type Params } from '@angular/router';

import { formatTime } from '../../../core/format/instant';
import { Connection, OFFLINE_REASON_ID } from '../../../core/shell/connection';
import { PageChrome } from '../../../core/shell/page-chrome';
import { Viewport } from '../../../core/shell/viewport';
import { LoadContent, LoadSkeleton, LoadState } from '../../../shared/ui/feedback';
import { Icon } from '../../../shared/ui/icon/icon';
import { createSelection } from '../../../shared/ui/lists';
import { SurfaceHistory } from '../../../shared/ui/surface';
import { filamentLinks } from '../data/filament-links';
import { FilamentStore } from '../data/filament-store';
import type { ShownList } from '../data/filament-types';
import {
  EMPTY_VIEW,
  isNarrowed,
  serverView,
  shownFromQuery,
  viewFromQuery,
} from '../data/list-address';
import { isUnreachable, localList } from '../data/local-list';
import { PrintResultForms } from '../../../shared/prints/result-form/print-result-forms';
import { SpoolChanges } from '../forms/spool-changes';
import { underListSentences } from '../list/list-sentences';
import { SpoolList } from '../list/spool-list';
import { FilamentSkeleton, FirstUse, SpoolsLoadFailed } from '../states/list-states';
import { ListNavigation } from './list-navigation';
import { SlotSection } from './slot-section';

@Component({
  selector: 'app-filament-page',
  imports: [
    FilamentSkeleton,
    FirstUse,
    Icon,
    LoadContent,
    LoadSkeleton,
    LoadState,
    RouterLink,
    SlotSection,
    SpoolList,
    SpoolsLoadFailed,
  ],
  host: { class: 'col g32' },
  template: `
    @if (!viewport.isPhone()) {
      <div class="row g12 wrap">
        <h1 class="t1 grow" tabindex="-1">Filament</h1>

        @if (!isFirstUse()) {
          <a
            class="btn"
            [routerLink]="connection.isOffline() ? null : links.addSpool"
            [attr.tabindex]="connection.isOffline() ? 0 : null"
            [attr.aria-disabled]="connection.isOffline() || null"
            [attr.aria-describedby]="offlineReason()"
          >
            <app-icon name="plus" />
            Add a spool
          </a>

          <a
            class="btn pri"
            [routerLink]="connection.isOffline() ? null : weigh.path"
            [attr.tabindex]="connection.isOffline() ? 0 : null"
            [attr.aria-disabled]="connection.isOffline() || null"
            [attr.aria-describedby]="offlineReason()"
          >
            <app-icon name="scale" />
            Weigh
          </a>
        }
      </div>
    } @else if (!isFirstUse() && !selection.selecting()) {
      <div class="row g8 flex-wrap">
        <a
          class="btn min-h-11 grow"
          [routerLink]="connection.isOffline() ? null : links.addSpool"
          [attr.tabindex]="connection.isOffline() ? 0 : null"
          [attr.aria-disabled]="connection.isOffline() || null"
          [attr.aria-describedby]="offlineReason()"
        >
          <app-icon name="plus" />
          Add a spool
        </a>

        <a
          class="btn pri min-h-11 grow"
          [routerLink]="connection.isOffline() ? null : weigh.path"
          [attr.tabindex]="connection.isOffline() ? 0 : null"
          [attr.aria-disabled]="connection.isOffline() || null"
          [attr.aria-describedby]="offlineReason()"
        >
          <app-icon name="scale" />
          Weigh
        </a>
      </div>
    }

    @if (changes.added(); as added) {
      <div class="row g12 flex-wrap">
        <a class="link min-h-11 py-3 wrap-anywhere" [routerLink]="links.spool(added.id)">
          {{ added.label }}{{ added.label === added.code ? '' : ' · ' + added.code }}
        </a>
        <a
          class="btn min-h-11"
          [routerLink]="links.labels([added.id]).path"
          [queryParams]="links.labels([added.id]).query"
          (click)="changes.added.set(null)"
        >
          Print a label
        </a>
        <button type="button" class="link min-h-11" (click)="changes.added.set(null)">
          Dismiss
        </button>
      </div>
    }

    @if (hasFailed()) {
      <app-spools-load-failed (retry)="store.list.reload()" />
    } @else {
      <app-load-state
        [resource]="store.list"
        failedTitle="Your spools didn’t load"
        safeText="Nothing is lost, your weights are safe."
        what="Loading your spools"
      >
        <ng-template appLoadSkeleton>
          <app-filament-skeleton />
        </ng-template>

        <ng-template appLoadContent>
          @if (answer(); as answered) {
            @if (missing().length) {
              <p class="s mb-2">
                {{
                  missing().length === 1
                    ? "1 print doesn't say which spool it used"
                    : missing().length + " prints don't say which spool they used"
                }}
                <button
                  class="btn quiet"
                  (click)="choosePrint(missing()[0], $any($event.currentTarget))"
                >
                  Choose
                </button>
              </p>
            }
            @if (isFirstUse()) {
              <app-first-use [isOffline]="connection.isOffline()" />
            } @else {
              @if (heldSpools(); as held) {
                @if (held.sentences.length && !(viewport.isPhone() && selection.selecting())) {
                  <div class="note warn mb-4">
                    <app-icon name="warn" />

                    <div class="col g8 min-w-0 grow">
                      <div class="col g4" role="status">
                        <p class="b">Some spools can’t be used for new plates yet</p>

                        @for (sentence of held.sentences; track $index) {
                          <p class="s wrap-anywhere">{{ sentence }}</p>
                        }
                      </div>

                      @if (!connection.isOffline()) {
                        <div class="row g8 wrap">
                          <a
                            class="btn"
                            [routerLink]="held.weigh.path"
                            [queryParams]="held.weigh.query"
                          >
                            Weigh
                          </a>

                          @if (held.confirm; as confirm) {
                            <a class="btn" [routerLink]="confirm">Confirm print</a>
                          }

                          @if (held.enterGrams; as enterGrams) {
                            <a class="btn" [routerLink]="enterGrams">Enter grams</a>
                          }
                        </div>
                      }
                    </div>
                  </div>
                }
              }

              <!-- On a phone a filtered list stands above the slots, so that it is in sight. -->
              <div class="flex flex-col gap-11">
                @if (store.slots(); as slots) {
                  @if (!(viewport.isPhone() && selection.selecting())) {
                    <app-slot-section
                      [class.order-2]="viewport.isPhone() && narrowed()"
                      [slots]="slots"
                      [offlineSince]="offlineSince()"
                    />
                  }
                }

                @if (localSince(); as time) {
                  <p class="s m" role="status">Couldn’t refresh. This was loaded at {{ time }}.</p>
                }

                <app-spool-list
                  [list]="answered.list"
                  [everything]="store.everything.data()"
                  [view]="view()"
                  [answeredKey]="answered.key"
                  [shown]="shown()"
                  [selection]="selection"
                  [offlineSince]="offlineSince()"
                  (viewChanged)="navigation.change($event)"
                  (shownChanged)="navigation.showMore(view(), $event)"
                  (enter)="openWhenOne($event)"
                />
              </div>
            }
          }
        </ng-template>
      </app-load-state>
    }
  `,
})
export class FilamentPage {
  private readonly forms = inject(PrintResultForms);
  protected readonly missing = computed(
    () =>
      (this.answer()?.list as { unassigned_print_ids?: string[] } | undefined)
        ?.unassigned_print_ids ?? [],
  );
  protected async choosePrint(printId: string, origin: HTMLElement): Promise<void> {
    const outcome = await this.forms.open({ use: 'change', printId, focus: 'spool' }, origin);
    if (outcome.kind === 'saved') this.store.list.reload();
  }

  /** Filters and order. It stays while a drawer covers the page, so the list doesn't move. */
  readonly query = input.required<Params>();

  protected readonly store = inject(FilamentStore);

  protected readonly changes = inject(SpoolChanges);

  protected readonly connection = inject(Connection);

  protected readonly viewport = inject(Viewport);

  private readonly router = inject(Router);

  private readonly history = inject(SurfaceHistory);

  protected readonly navigation = new ListNavigation(
    () => this.view(),
    () => this.local() !== null,
  );

  protected readonly links = filamentLinks;

  protected readonly weigh = filamentLinks.weigh();

  protected readonly view = computed(() => viewFromQuery(this.query()), {
    equal: (first, second) => JSON.stringify(first) === JSON.stringify(second),
  });

  protected readonly shown = computed(() => shownFromQuery(this.query()));

  protected readonly narrowed = computed(() => isNarrowed(this.view()));

  private readonly isUnreachable = computed(() =>
    isUnreachable(this.connection.isOffline(), this.store.list.problem()),
  );

  /**
   * The rows for the address out of what was loaded before, while the server can't be reached and
   * the list on screen answers something else.
   */
  private readonly local = computed(() => {
    if (!this.isUnreachable() || !this.store.list.outdated()) {
      return null;
    }

    return localList(this.view(), this.store.loadedLists());
  });

  /** `"18:16"` while the rows come from an earlier answer, else null. */
  protected readonly localSince = computed(() => {
    const local = this.local();

    return local ? formatTime(new Date(local.receivedAt).toISOString()) : null;
  });

  /**
   * The answer on screen with the name of the question it answers; the old one stays until the new
   * one is there. The name leaves out "used up", which only adds rows.
   */
  protected readonly answer = computed(() => {
    const local = this.local();
    const list: ShownList | undefined = local?.list ?? this.store.list.data();

    if (!list) {
      return null;
    }

    const question = local
      ? serverView(this.view())
      : this.store.questionOf(this.store.list.data()!);
    const key = JSON.stringify({ ...question, usedup: undefined });

    // Only the server adds up grams, so without it no sum is shown, also not an earlier one.
    const shownList = this.isUnreachable() ? { ...list, free_total: null } : list;

    return { list: shownList, key };
  });

  protected readonly heldSpools = computed(() => {
    const prints = this.answer()?.list.in_the_way ?? [];
    const ended = prints.filter((print) => print.phase === 'ended');
    const missingGrams = prints.filter((print) => print.phase === 'grams_unknown');
    const spools = new Set(
      prints.flatMap((print) => [...print.spools, ...print.may_use].map((spool) => spool.id)),
    );
    let confirm: string | null = null;

    if (ended.length === 1) {
      confirm = filamentLinks.confirmPrint(ended[0].attempt_id);
    } else if (ended.length > 1) {
      confirm = filamentLinks.confirmPrints;
    }

    return {
      sentences: underListSentences(prints, this.offlineSince()),
      weigh: filamentLinks.weigh(spools.size === 1 ? [...spools][0] : undefined),
      confirm,
      enterGrams:
        missingGrams.length === 1
          ? filamentLinks.confirmPrint(missingGrams[0].attempt_id)
          : missingGrams.length > 1
            ? filamentLinks.confirmPrints
            : null,
    };
  });

  protected readonly selection = createSelection({ query: () => this.answer()?.key ?? '' });

  /** Nothing was ever added: no slots, only the way to start (H20). */
  protected readonly isFirstUse = computed(() => {
    const list = this.answer()?.list;

    return (
      !!list &&
      !this.narrowed() &&
      list.total === 0 &&
      list.used_up_count === 0 &&
      list.spools_in_use === 0
    );
  });

  protected readonly hasFailed = computed(() => {
    const list = this.store.list;

    return list.status() === 'failed' && !list.problem()?.isConnectionProblem;
  });

  /** When what the printer said about its slots was last read, while we can't ask. */
  protected readonly offlineSince = computed(() =>
    this.connection.isOffline() ? this.store.slotsReceivedAt() : null,
  );

  protected readonly offlineReason = computed(() =>
    this.connection.isOffline() ? OFFLINE_REASON_ID : null,
  );

  /** The text that Enter was pressed on, until its answer is there. */
  private readonly entered = signal<{ q: string; answeredAt: number | null } | null>(null);

  constructor() {
    this.store.watchList(() => serverView(this.view()));
    this.store.watchEverything(() => {
      const { q, sort } = this.view();

      return this.narrowed() ? serverView({ ...EMPTY_VIEW, q, sort }) : undefined;
    });
    this.store.watchSlots();

    inject(PageChrome).describe(() => ({
      actions: [
        { icon: 'plus', label: 'Add a spool', link: filamentLinks.addSpool, needsConnection: true },
      ],
    }));

    effect(() => this.openOnlyResult());

    // On a phone, Back ends selecting before it leaves the page.
    effect((onCleanup) => {
      if (this.viewport.isPhone() && this.selection.selecting()) {
        const release = untracked(() => this.history.hold(() => this.selection.end()));

        onCleanup(release);
      }
    });

    inject(DestroyRef).onDestroy(() => this.selection.end());
  }

  /** Enter in the search: opens the spool once the answer for the typed text has one row. */
  protected openWhenOne(q: string): void {
    const isAnswered =
      q === this.view().q && !this.store.list.busy() && !this.store.list.outdated();

    // With the answer already there, no new one comes to wait for.
    this.entered.set({ q, answeredAt: isAnswered ? null : this.store.list.updatedAt() });
  }

  private openOnlyResult(): void {
    const list = this.store.list;
    const entered = this.entered();
    const local = this.local();

    if (!entered || entered.q !== this.view().q) {
      return;
    }

    const isWaiting =
      !local && (list.busy() || list.outdated() || list.updatedAt() === entered.answeredAt);

    if (isWaiting) {
      return;
    }

    const items = (local?.list ?? list.data())?.items;

    untracked(() => {
      this.entered.set(null);

      if (items?.length === 1) {
        void this.router.navigateByUrl(filamentLinks.spool(items[0].spool.id));
      }
    });
  }
}
