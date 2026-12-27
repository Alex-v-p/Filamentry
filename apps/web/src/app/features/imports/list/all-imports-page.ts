/** All imports (B37, B38, B39, B42): every file on its way in, with search and filters. */
import { Component, computed, effect, inject, signal } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { firstValueFrom } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { RequestKey } from '../../../core/api/idempotency';
import { ApiProblem } from '../../../core/api/problem';
import { createResource } from '../../../core/data/resource';
import { choiceFilter, shownFilter, textFilter, urlFilters } from '../../../core/data/url-filters';
import { formatFileSize } from '../../../shared/adding/file-size';
import { LoadContent, LoadSkeleton, LoadState, Status } from '../../../shared/ui/feedback';
import { SearchField } from '../../../shared/ui/forms';
import { ShowMore } from '../../../shared/ui/lists';
import { Toasts } from '../../../shared/ui/toast';
import { pastMoment } from '../../library/tiles/tile-dates';
import type { ImportList, ImportRow } from '../../add/data/import-types';
import { reasonFor } from '../../add/text/reason-words';
import { foundWords, isBeingRead, rowAction, statusWords } from '../../add/text/status-words';
import { MOST_TO_REVIEW, canTick, needsYou, sourceWords } from '../data/list-words';

const STEP = 50;

/** The server gives at most this many rows at once. */
const MOST_ROWS = 200;

const WHILE_READING_MS = 2_000;

const OTHERWISE_MS = 30_000;

const STATUSES = ['all', 'needs_you', 'checking', 'added', 'turned_down'] as const;

const SOURCES = ['any', 'computer', 'phone', 'folder'] as const;

const TIMES = ['any', 'today', '7d', '30d'] as const;

const SORTS = ['newest', 'oldest', 'name'] as const;

type StatusChoice = (typeof STATUSES)[number];

const CHIPS: Record<StatusChoice, string> = {
  all: 'All',
  needs_you: 'Needs you',
  checking: 'Checking',
  added: 'Added',
  turned_down: 'Turned down',
};

@Component({
  selector: 'app-all-imports-page',
  imports: [LoadContent, LoadSkeleton, LoadState, RouterLink, SearchField, ShowMore, Status],
  templateUrl: './all-imports-page.html',
  host: { class: 'block' },
})
export class AllImportsPage {
  private readonly api = inject(ApiClient);

  private readonly router = inject(Router);

  private readonly toasts = inject(Toasts);

  protected readonly filters = urlFilters({
    q: textFilter(),
    status: choiceFilter(STATUSES, 'all'),
    from: choiceFilter(SOURCES, 'any'),
    within: choiceFilter(TIMES, 'any'),
    sort: choiceFilter(SORTS, 'newest'),
    shown: shownFilter(STEP),
  });

  protected readonly statuses = STATUSES;

  protected readonly chips = CHIPS;

  protected readonly step = STEP;

  protected readonly mostRows = MOST_ROWS;

  protected readonly mostToReview = MOST_TO_REVIEW;

  private readonly ticked = signal<ReadonlySet<string>>(new Set());

  protected readonly openReason = signal('');

  protected readonly list = createResource<Record<string, unknown>, ImportList>({
    params: () => this.query(),
    load: (query) => this.api.get('/api/v1/imports/files', { query }),
    keepPrevious: true,
  });

  protected readonly rows = computed(() =>
    (this.list.data()?.items ?? []).map((row) => ({
      row,
      status: statusWords(row.status),
      action: rowAction(row),
      facts: [
        row.size_bytes === null ? null : formatFileSize(row.size_bytes),
        sourceWords(row),
        row.goes_with.length > 0
          ? `and ${row.goes_with.map((one) => one.file_name).join(', ')}`
          : null,
        pastMoment(row.created_at, Date.now()),
      ]
        .filter(Boolean)
        .join(', '),
      found: foundWords(row),
      canTick: canTick(row),
      isBeingRead: isBeingRead(row.status),
    })),
  );

  /** Only rows that are shown count; a tick on a row that left is forgotten. */
  protected readonly selected = computed(() =>
    (this.list.data()?.items ?? []).filter((row) => canTick(row) && this.ticked().has(row.id)),
  );

  protected readonly toReview = computed(() => this.selected().filter(needsYou));

  protected readonly allTicked = computed(() => {
    const tickable = this.rows().filter((row) => row.canTick).length;

    return tickable > 0 && this.selected().length === tickable;
  });

  protected readonly isFiltered = computed(() => {
    const { q, status, from, within } = this.filters.values();

    return q !== '' || status !== 'all' || from !== 'any' || within !== 'any';
  });

  constructor() {
    this.keepFresh();
  }

  protected countOf(status: StatusChoice): number | null {
    return this.list.data()?.counts[status] ?? null;
  }

  protected choose(name: 'from' | 'within' | 'sort', event: Event): void {
    const value = (event.target as HTMLSelectElement).value;

    void this.filters.set({ [name]: value });
  }

  protected tick(id: string): void {
    const next = new Set(this.ticked());

    if (!next.delete(id)) {
      next.add(id);
    }

    this.ticked.set(next);
  }

  protected tickAll(): void {
    const tickable = this.rows()
      .filter((row) => row.canTick)
      .map((row) => row.row.id);

    this.ticked.set(new Set(this.allTicked() ? [] : tickable));
  }

  protected clearSelection(): void {
    this.ticked.set(new Set());
  }

  protected review(): void {
    const ids = this.toReview().map((row) => row.id);

    void this.router.navigate(['/imports/review'], { queryParams: { ids: ids.join(',') } });
  }

  protected reasonOf(row: ImportRow): string {
    const reason = reasonFor(row.reason_code, row);

    return `${reason.short}. ${reason.text}`;
  }

  /** "Discard", "Remove from list" and "Cancel" are one call; "Undo" puts the rows back. */
  protected async discard(rows: readonly ImportRow[], done: string): Promise<void> {
    const ids = rows.map((row) => row.id);

    try {
      await firstValueFrom(
        this.api.post('/api/v1/imports/files/discard', {
          body: { ids },
          idempotencyKey: new RequestKey().keyFor(ids),
        }),
      );
    } catch (error) {
      this.toasts.error(`Nothing was changed. ${ApiProblem.from(error).detail}`);
      return;
    }

    this.clearSelection();
    this.list.reload();
    this.toasts.success(done, { action: { label: 'Undo', run: () => this.putBack(ids) } });
  }

  protected discardSelected(): void {
    const rows = this.selected();
    const words = rows.length === 1 ? `${rows[0].file_name} was` : `${rows.length} files were`;

    void this.discard(rows, `${words} discarded`);
  }

  private async putBack(ids: string[]): Promise<void> {
    try {
      await firstValueFrom(
        this.api.post('/api/v1/imports/files/put-back', {
          body: { ids },
          idempotencyKey: new RequestKey().keyFor(ids),
        }),
      );
    } catch (error) {
      this.toasts.error(`It isn’t back. ${ApiProblem.from(error).detail}`);
    }

    this.list.reload();
  }

  private query(): Record<string, unknown> {
    const { q, status, from, within, sort, shown } = this.filters.values();

    return {
      text: q || undefined,
      status: status === 'all' ? undefined : status,
      from: from === 'any' ? undefined : from,
      within: within === 'any' ? undefined : within,
      sort,
      limit: Math.min(shown, MOST_ROWS),
    };
  }

  private keepFresh(): void {
    const isReading = computed(() => this.rows().some((row) => row.isBeingRead));

    effect((onCleanup) => {
      const timer = setInterval(
        () => this.list.reload(),
        isReading() ? WHILE_READING_MS : OTHERWISE_MS,
      );

      onCleanup(() => clearInterval(timer));
    });
  }
}
