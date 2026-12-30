/** The history of the app, its filters and undo (docs/design/D9.md, "Behaviour: activity"). */
import {
  Component,
  DOCUMENT,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { firstValueFrom } from 'rxjs';

import { SavedMessages } from '../../shared/prints/result-form/saved-messages';
import { ApiClient } from '../../core/api/api-client';
import { createResource } from '../../core/data/resource';
import { urlFilters } from '../../core/data/url-filters';
import { SaveActions } from '../../core/saves/save-actions';
import { Connection } from '../../core/shell/connection';
import { Viewport } from '../../core/shell/viewport';
import { LoadContent, LoadSkeleton } from '../../shared/ui/feedback/load-slots';
import { LoadState } from '../../shared/ui/feedback/load-state';
import { ShowNew } from '../../shared/ui/feedback/show-new';
import { SkeletonRows } from '../../shared/ui/feedback/skeletons';
import { injectLocalNow } from '../../shared/ui/forms/fields/local-now';
import { Icon } from '../../shared/ui/icon/icon';
import { DemoState } from '../../core/demo/demo-state';
import { demoShare } from '../../shared/ui/numbers/demo-text';
import { Surfaces, focusPage } from '../../shared/ui/surface';
import { Toasts } from '../../shared/ui/toast';
import {
  ActivityQuery,
  ActivityView,
  activityFilterSpec,
  isFiltered,
  queryOf,
} from './data/activity-address';
import { createFeed } from './data/activity-feed';
import type { DaysAnswer, Entry, Group } from './data/activity-types';
import { dayHeading, everythingText, shownDays } from './data/entry-words';
import { groupKey } from './data/feed-merge';
import { entriesWord, filterTail } from './data/filter-words';
import { ActivityFilterBar } from './filters/filter-bar';
import { ActivityRow, UndoAsked } from './list/activity-row';
import { ActivityUndo } from './undo/activity-undo';
import { openUndoDialog } from './undo/undo-dialog';

/** An entry that a link leads to and that isn't in the list yet. */
interface WantedEntry {
  id: string;

  occurredAt: string;

  /** The filters were cleared for it, and the list without them is on its way. */
  waitsForRows: boolean;
}

const COUNT_WORDS = { one: 'entry', many: 'entries' };

@Component({
  selector: 'app-activity-page',
  imports: [
    ActivityFilterBar,
    ActivityRow,
    Icon,
    LoadContent,
    LoadSkeleton,
    LoadState,
    ShowNew,
    SkeletonRows,
  ],
  host: { class: 'page col g16 max-md:px-4 max-md:pt-3' },
  template: `
    <header class="col g4">
      <h1 class="t1" tabindex="-1" [class.sr]="viewport.isPhone()">Activity</h1>

      @if (!viewport.isPhone()) {
        <p class="m">
          Everything that changed, when, and who did it. Entries are never edited. Undo adds a new
          one.
        </p>
      }
    </header>

    <app-activity-filter-bar
      [view]="view()"
      [itemName]="itemName()"
      (changed)="change($event)"
      (cleared)="clear()"
    />

    @if (narrowed() && feed.totals(); as totals) {
      <p data-result-line role="status" tabindex="-1">
        <b>{{ entriesWord(totals.total) }}</b>

        <span class="m">{{ tail() }}</span>

        @if (viewport.isPhone()) {
          <button
            type="button"
            class="link ml-2 min-h-11 border-0 bg-transparent p-0"
            (click)="clear()"
          >
            Clear all
          </button>
        }
      </p>
    }

    <app-show-new [count]="feed.newCount()" [words]="countWords" (show)="showNew()" />

    <app-load-state
      [resource]="feed.first"
      failedTitle="The history didn’t load"
      safeText="Nothing is lost."
      what="Loading the history"
      (loaded)="rowsLoaded()"
      (stepFailed)="stepFailed()"
    >
      <ng-template appLoadSkeleton>
        <app-skeleton-rows />
      </ng-template>

      <ng-template appLoadContent>
        @if (feed.days().length) {
          @if (hasSignIns() && !narrowed()) {
            <button type="button" class="btn quiet" (click)="showSignIns.set(!showSignIns())">
              {{ showSignIns() ? 'Hide sign-ins' : 'Show sign-ins' }}
            </button>
          }
          <div class="col g24">
            @for (day of visibleDays(); track day.day) {
              <section class="col g8">
                <h2 class="t2">{{ heading(day.day) }}</h2>

                <ul class="panel">
                  @for (group of day.groups; track keyOf(group)) {
                    <li
                      appActivityRow
                      [group]="group"
                      (undo)="undo($event)"
                      (showEntry)="showEntry($event)"
                    ></li>
                  }
                </ul>
              </section>
            }

            @if (feed.isLoadingOlder()) {
              <app-skeleton-rows [count]="2" />
            }

            <div class="row g16 wrap">
              @if (feed.olderFailed()) {
                <p class="err-t" role="alert">
                  <app-icon name="warn" [size]="16" />
                  Older entries didn’t load
                </p>

                <button type="button" class="btn sm" (click)="showOlder()">Try again</button>
              } @else if (feed.hasOlder()) {
                <button
                  type="button"
                  class="btn max-md:w-full"
                  [attr.aria-disabled]="feed.isLoadingOlder() || null"
                  (click)="showOlder()"
                >
                  Show older
                </button>
              }

              <p class="s m">{{ footer() }}</p>

              @if (!feed.hasOlder() && everything(); as sentence) {
                <p class="s m">{{ sentence }}</p>
              }
            </div>
          </div>
        } @else if (narrowed()) {
          <div class="col g12 items-start">
            <app-icon name="search" [size]="28" />

            <h2 class="t2">No entries{{ tail() }}</h2>

            @if (offer(); as offer) {
              <p class="m">There are {{ offer.words }}.</p>
            }

            <div class="row g8 wrap">
              @if (offer(); as offer) {
                <button type="button" class="btn sm" (click)="widen(offer.without)">
                  Show those {{ offer.count }}
                </button>
              }

              <button type="button" class="btn sm quiet" (click)="clear()">Clear all</button>
            </div>
          </div>
        } @else {
          <div class="col g12 items-start">
            <app-icon name="history" [size]="28" />

            <h2 class="t2">Nothing has happened yet</h2>

            <p class="m">Add a model or weigh a spool and it shows up here.</p>
          </div>
        }
      </ng-template>
    </app-load-state>
  `,
})
export class ActivityPage {
  protected readonly viewport = inject(Viewport);

  protected readonly countWords = COUNT_WORDS;

  protected readonly entriesWord = entriesWord;

  protected readonly keyOf = groupKey;

  private readonly filters = urlFilters(activityFilterSpec);

  protected readonly view = this.filters.values;

  private readonly now = injectLocalNow();

  protected readonly feed = createFeed(() => queryOf(this.view(), this.now().day));

  private readonly api = inject(ApiClient);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  private readonly saves = inject(SaveActions);

  private readonly undos = inject(ActivityUndo);

  private readonly demoState = inject(DemoState);

  private readonly connection = inject(Connection);

  private readonly injector = inject(Injector);

  private readonly document = inject(DOCUMENT);

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  /** The entry whose undo was asked for here: its row gets the focus. */
  private askedUndo: string | null = null;

  /** The entry that is looked for. Another filter or another link ends the search. */
  private wantedEntry: WantedEntry | null = null;

  protected readonly narrowed = computed(() => isFiltered(this.view()));

  private readonly prints = inject(SavedMessages);
  protected readonly showSignIns = signal(false);
  protected readonly hasSignIns = computed(() =>
    this.feed
      .days()
      .some((day) =>
        day.groups.some((group) => group.steps.every((step) => step.action === 'auth.signed_in')),
      ),
  );
  protected readonly visibleDays = computed(() =>
    this.showSignIns() || this.narrowed()
      ? this.feed.days()
      : this.feed
          .days()
          .map((day) => ({
            ...day,
            groups: day.groups.filter(
              (group) => !group.steps.every((step) => step.action === 'auth.signed_in'),
            ),
          }))
          .filter((day) => day.groups.length),
  );
  private readonly itemInList = computed(() => {
    const id = this.view().item;
    const items = this.feed
      .days()
      .flatMap((day) => day.groups)
      .flatMap((group) => group.steps)
      .flatMap((step) => step.items);

    return items.find((item) => item.id === id) ?? null;
  });

  /** With other filters on, the list may hold no entry to take the name from. */
  private readonly itemAlone = createResource({
    params: () => {
      const id = this.view().item;

      return id && !this.itemInList() ? id : undefined;
    },
    load: (id) => this.api.get('/api/v1/activity', { query: { item_id: [id], limit: 1 } }),
  });

  protected readonly itemName = computed(() => {
    const id = this.view().item;
    const item =
      this.itemInList() ?? this.itemAlone.data()?.items[0]?.items.find((one) => one.id === id);

    return [item?.name, item?.code].filter(Boolean).join(' ');
  });

  protected readonly tail = computed(() =>
    filterTail(this.view(), this.itemName(), this.now().day),
  );

  /** What is left without the Result filter, else without the date (D9, "No results"). */
  private readonly without = computed<Partial<ActivityView> | null>(() => {
    const view = this.view();

    if (this.feed.totals()?.total !== 0 || !this.narrowed()) {
      return null;
    }

    if (view.result.length) {
      return { result: [] };
    }

    return view.when || view.from || view.to ? { when: '', from: '', to: '' } : null;
  });

  private readonly others = createResource<ActivityQuery, DaysAnswer>({
    params: () => {
      const without = this.without();

      return without ? queryOf({ ...this.view(), ...without }, this.now().day) : undefined;
    },
    load: (query) => this.api.get('/api/v1/activity/days', { query }),
  });

  protected readonly offer = computed(() => {
    const without = this.without();
    const count = this.others.data()?.totals.total;

    if (!without || !count) {
      return null;
    }

    const tail = filterTail({ ...this.view(), ...without }, this.itemName(), this.now().day);
    const other = count === 1 ? 'other entry' : 'other entries';

    return { without, count, words: `${count} ${other}${tail}` };
  });

  protected readonly footer = computed(() => {
    const days = this.feed.days();
    const totals = this.feed.totals();

    if (!days.length || !totals) {
      return '';
    }

    const shown = shownDays(days.at(-1)!.day, days[0].day, this.now().day);
    const demo =
      this.demoState.showsMarks() && totals.sample_total
        ? `, ${demoShare(totals.sample_total)}`
        : '';

    return `${shown} ${entriesWord(totals.total)} in all${demo}.`;
  });

  protected readonly everything = computed(() => {
    const oldestAt = this.feed.totals()?.oldest_at;

    return oldestAt ? everythingText(oldestAt, this.now().day) : null;
  });

  constructor() {
    // The one that was there when the page opened is in the list already.
    let seen = untracked(this.undos.done);

    effect(() => {
      const done = this.undos.done();

      untracked(() => {
        if (done && done !== seen) {
          seen = done;
          void this.showUndone(done.undone, done.added);
        }
      });
    });

    let restored = untracked(this.connection.restored);

    effect(() => {
      const count = this.connection.restored();

      untracked(() => {
        if (count !== restored) {
          restored = count;
          this.feed.first.reload();
        }
      });
    });
  }

  protected heading(day: string): string {
    return dayHeading(day, this.now().day);
  }

  protected change(changes: Partial<ActivityView>): void {
    this.wantedEntry = null;
    void this.filters.set(changes);
  }

  protected clear(): void {
    this.wantedEntry = null;
    void this.filters.clear();
    // "Clear all" goes away with the filters.
    this.focusAfterRender(() => focusPage(this.document));
  }

  protected widen(without: Partial<ActivityView>): void {
    this.wantedEntry = null;
    void this.filters.set(without);
    this.focusAfterRender(() => focusPage(this.document));
  }

  protected rowsLoaded(): void {
    this.filters.rowsLoaded();

    if (this.wantedEntry?.waitsForRows && !this.narrowed()) {
      this.wantedEntry.waitsForRows = false;
      void this.loadUntilShown(this.wantedEntry);
    }
  }

  protected stepFailed(): void {
    this.wantedEntry = null;

    const retry = this.filters.undoStep();

    this.toasts.error('The history didn’t load.', {
      action: retry ? { label: 'Try again', run: retry } : undefined,
    });
  }

  protected showNew(): void {
    const added = this.feed.showNew();
    const newest = added[0];

    // The button goes away with what it showed.
    this.focusAfterRender(() => {
      if (!newest || !this.focusRow(groupKey(newest))) {
        focusPage(this.document);
      }
    });
  }

  protected async showOlder(): Promise<void> {
    const added = await this.feed.showOlder();

    if (added && !this.feed.hasOlder()) {
      this.focusAfterRender(() => this.focusRow(added));
    }
  }

  /** "Undone at 18:02" and "Open entry". The filters stay when there is no such entry any more. */
  protected async showEntry(eventId: string): Promise<void> {
    this.wantedEntry = null;

    if (this.focusEntry(eventId)) {
      return;
    }

    const wanted: WantedEntry = { id: eventId, occurredAt: '', waitsForRows: false };

    this.wantedEntry = wanted;

    const found = await firstValueFrom(
      this.api.get('/api/v1/activity/{event_id}', { path: { event_id: eventId } }),
    ).catch(() => null);

    if (this.wantedEntry !== wanted) {
      return;
    }

    if (!found) {
      this.endSearch(wanted);

      return;
    }

    wanted.occurredAt = found.event.occurred_at;

    if (this.narrowed()) {
      wanted.waitsForRows = true;
      void this.filters.clear();
    } else {
      void this.loadUntilShown(wanted);
    }
  }

  private async loadUntilShown(wanted: WantedEntry): Promise<void> {
    while (
      !this.groupOf(wanted.id) &&
      this.isOlderThanList(wanted) &&
      this.feed.hasOlder() &&
      !this.feed.isLoadingOlder()
    ) {
      await this.feed.showOlder();

      if (this.wantedEntry !== wanted) {
        return;
      }

      if (this.feed.olderFailed()) {
        break;
      }
    }

    // It was written after the list was read, and still waits behind "Show new entries".
    if (!this.groupOf(wanted.id) && !this.isOlderThanList(wanted)) {
      await this.feed.readAgain(wanted.id).catch(() => undefined);
    }

    if (this.wantedEntry === wanted) {
      this.endSearch(wanted);
    }
  }

  private isOlderThanList({ occurredAt }: WantedEntry): boolean {
    const oldest = this.feed.days().at(-1)?.groups.at(-1);

    return !!oldest && Date.parse(occurredAt) < Date.parse(oldest.occurred_at);
  }

  private endSearch(wanted: WantedEntry): void {
    this.wantedEntry = null;

    if (this.groupOf(wanted.id)) {
      this.focusAfterRender(() => this.focusEntry(wanted.id));
    } else {
      this.toasts.error('That entry can’t be shown.');
    }
  }

  protected undo({ entry, button }: UndoAsked): void {
    if (typeof entry.facts['print_undo_id'] === 'string') {
      void this.prints
        .undo(entry.target_label ?? 'this print', entry.facts['print_undo_id'])
        .then(() => this.readStates());
      return;
    }
    this.askedUndo = entry.id;

    // A tag that AI added by itself is taken back at once (D9, board F12.20).
    if (entry.actor_type === 'ai' && entry.action === 'tag.added') {
      this.removeAiTag(entry, button);

      return;
    }

    openUndoDialog(this.surfaces, button, {
      entry,
      openEntry: (eventId) => void this.showEntry(eventId),
      refused: () => void this.readStates(),
    });
  }

  private removeAiTag(entry: Entry, button: HTMLElement): void {
    const tag = entry.sentence.find((part) => part.type === 'accepted_tag');
    const model = entry.items.find((item) => item.kind === 'model');
    const removed =
      tag?.type === 'accepted_tag' && model?.name
        ? `“${tag.text}” removed from ${model.name}`
        : 'Undone';

    void this.saves.run({
      doing: 'undoing the tag',
      subject: entry.id,
      notDone: 'Couldn’t undo this.',
      about: button,
      send: (idempotencyKey) =>
        this.api.post('/api/v1/activity/{event_id}/undo', {
          path: { event_id: entry.id },
          idempotencyKey,
        }),
      refused: () => void this.readStates(),
      done: (result) => {
        void this.showUndone(entry.id, result?.event_id ?? null);
        this.toasts.success(removed, {
          action: result
            ? { label: 'Put back', run: () => this.putBack(result.event_id) }
            : undefined,
        });
      },
    });
  }

  private putBack(eventId: string): void {
    void this.saves.run({
      doing: 'putting the tag back',
      subject: eventId,
      notDone: 'Couldn’t undo this.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/activity/{event_id}/undo', {
          path: { event_id: eventId },
          idempotencyKey,
        }),
      refused: () => void this.readStates(),
      done: (result) => void this.showUndone(eventId, result?.event_id ?? null),
    });
  }

  /** After a refusal: another device was first, so the rows show an older state. */
  private async readStates(): Promise<void> {
    await this.feed.readStates().catch(() => this.feed.first.reload());
  }

  private async showUndone(undone: string, added: string | null): Promise<void> {
    const wasAskedHere = this.askedUndo === undone;

    try {
      await this.feed.readAgain(added);
    } catch {
      // The list still shows the old state; reading it as a whole says so.
      this.feed.first.reload();

      return;
    }

    if (wasAskedHere) {
      this.askedUndo = null;
      // Its Undo button is gone.
      this.focusAfterRender(() => {
        if (!this.focusEntry(undone)) {
          focusPage(this.document);
        }
      });
    }
  }

  private groupOf(eventId: string): Group | undefined {
    return this.feed
      .days()
      .flatMap((day) => day.groups)
      .find((one) => one.steps.some((step) => step.id === eventId));
  }

  private focusEntry(eventId: string): boolean {
    const group = this.groupOf(eventId);

    return !!group && this.focusRow(groupKey(group));
  }

  private focusRow(key: string): boolean {
    const row = this.element.querySelector<HTMLElement>(`[data-entry="${key}"]`);

    row?.focus();
    row?.scrollIntoView?.({ block: 'nearest' });

    return !!row;
  }

  private focusAfterRender(focus: () => void): void {
    afterNextRender(focus, { injector: this.injector });
  }
}
