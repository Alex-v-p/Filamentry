/** The bar while selecting: boards G47 to G49. */
import { Component, DestroyRef, computed, effect, inject, signal, untracked } from '@angular/core';
import { Observable, Subscription, map, of, switchMap, tap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { BUILT_PAGES } from '../../../core/shell/built-pages';
import { Connection } from '../../../core/shell/connection';
import { Icon } from '../../../shared/ui/icon/icon';
import type { IconName } from '../../../shared/ui/icon/icons';
import { SelectionBar } from '../../../shared/ui/lists/selection-bar';
import { Surfaces } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { openSuggestTagsDialog } from '../../ai/tags/suggest-tags-dialog';
import { CollectionDialogs } from '../collections/collection-dialogs';
import { LibraryAddress } from '../data/library-address';
import { LibraryFacts } from '../data/library-facts';
import { CatalogueQuery, catalogueQuery } from '../data/library-query';
import { LibraryStore } from '../data/library-store';
import type { ModelSummary } from '../data/library-types';
import { SaveSearch } from '../saved/save-search';
import { LibraryChanges } from '../tags/library-changes';
import { TagDialog } from '../tags/tag-dialog';
import { ArchiveSomeData, ArchiveSomeDialog } from './archive-some-dialog';
import { BulkActions } from './bulk-actions';
import { LibrarySelection, MOST_SELECTED } from './library-selection';
import { SelectableModel, SelectedModels } from './selected-models';

const MODELS_PER_REQUEST = 200;

const OFFLINE = 'Needs a connection';

const NONE_ARCHIVABLE = 'None of these can be archived. They’re in your plan or printing now.';

interface BarAction {
  text: string;

  icon: IconName;

  /** Why it can't be used now. */
  unavailable: string | null;

  run: (origin: HTMLElement) => void;
}

@Component({
  selector: 'app-selection-actions',
  imports: [Icon, SelectionBar],
  template: `
    @if (selection.selecting()) {
      <app-selection-bar
        #bar
        form="floating"
        label="Selected models"
        [selection]="barSelection"
        [reason]="reason()"
      >
        <button selectionStart type="button" class="btn sm quiet" (click)="toggleAll()">
          {{ isAllSelected() ? 'Select none' : 'Select all ' + (listCount() ?? '') }}
        </button>

        @for (action of actions(); track action.icon) {
          <button
            type="button"
            class="btn sm quiet"
            [attr.aria-disabled]="action.unavailable ? true : null"
            [attr.aria-describedby]="action.unavailable ? bar.reasonId : null"
            (click)="choose(action, $event)"
          >
            <app-icon [name]="action.icon" />
            {{ action.text }}
          </button>
        }
      </app-selection-bar>
    }
  `,
})
export class SelectionActions {
  protected readonly selection = inject(LibrarySelection);

  private readonly address = inject(LibraryAddress);

  private readonly store = inject(LibraryStore);

  private readonly facts = inject(LibraryFacts);

  private readonly api = inject(ApiClient);

  private readonly connection = inject(Connection);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  private readonly bulk = inject(BulkActions);

  private readonly tags = inject(TagDialog);

  private readonly collections = inject(CollectionDialogs);

  private readonly changes = inject(LibraryChanges);

  private readonly selectedModels = inject(SelectedModels);

  /** The read of "Select all" that is on its way. */
  private selectingAll: Subscription | null = null;

  /** What the shared bar reads and ends. */
  protected readonly barSelection = this.selection.asSelection();

  /** "Fits filament on hand" and a gram filter show rows that the list itself doesn't count. */
  private readonly sectioned = computed(() => {
    const question = this.address.question();

    if (!question || !this.selection.selecting()) {
      return undefined;
    }

    const { fits, maxg } = question.filters;

    if (!fits && !maxg) {
      return undefined;
    }

    return { form: fits ? ('fits' as const) : ('grams' as const), query: catalogueQuery(question) };
  });

  private readonly sectionIds = createResource<
    { form: 'fits' | 'grams'; query: CatalogueQuery },
    string[]
  >({
    params: () => this.sectioned(),
    load: ({ form, query }) => this.loadSectionIds(form, query),
  });

  protected readonly listCount = computed(() =>
    this.sectioned() ? (this.sectionIds.data()?.length ?? null) : this.store.total(),
  );

  protected readonly isAllSelected = computed(() => {
    const count = this.listCount();

    return !!count && this.selection.count() >= Math.min(count, MOST_SELECTED);
  });

  /** The selected models that are known here, from the page or from "Select all". */
  private readonly selected = computed(() => {
    const shown = new Map(this.store.models().map((model) => [model.id, model]));

    return [...this.selection.ids()].map(
      (id): SelectableModel | null => shown.get(id) ?? this.selection.readModel(id),
    );
  });

  /**
   * The selected models that neither the page nor an up-to-date copy knows, with the library's
   * revision so that a change reads them again. As text: the same need doesn't read twice.
   */
  private readonly unread = computed(() => {
    const ids = [...this.selection.ids()];
    const selected = this.selected();
    const missing = ids.filter((_, index) => selected[index] === null);

    return missing.length ? JSON.stringify([this.changes.revision(), ...missing]) : undefined;
  });

  private readonly allStarred = computed(() => {
    const selected = this.selected();

    return selected.length > 0 && selected.every((model) => model?.favourite === true);
  });

  private readonly printingIds = computed(() =>
    [...this.selection.ids()].filter((id) => {
      const state = this.facts.of(signal(id))();

      return state.state === 'ready' && !!state.facts.prints.value?.running;
    }),
  );

  private readonly plannedIds = computed(() =>
    [...this.selection.ids()].filter((id) => {
      const state = this.facts.of(signal(id))();

      return state.state === 'ready' && !!state.facts.plan.value;
    }),
  );

  /** Printing now or in the plan. What isn't known is left to the server. */
  private readonly blockedIds = computed(
    () => new Set([...this.printingIds(), ...this.plannedIds()]),
  );

  private readonly noneArchivable = computed(() => {
    const count = this.selection.count();

    return count > 0 && this.blockedIds().size === count;
  });

  protected readonly reason = computed(() => {
    if (this.connection.isOffline()) {
      return OFFLINE;
    }

    if (!this.selection.count()) {
      return 'Select something first';
    }

    return this.noneArchivable() ? NONE_ARCHIVABLE : null;
  });

  protected readonly actions = computed<BarAction[]>(() => {
    const offline = this.connection.isOffline() ? OFFLINE : null;
    const unavailable = offline ?? (this.selection.count() ? null : 'Select something first');
    const isUnstar = this.allStarred();

    return [
      {
        text: 'Tags',
        icon: 'edit',
        unavailable,
        run: (origin) => this.tags.open(this.ids(), origin, this.known()),
      },
      ...(BUILT_PAGES.suggestedTags
        ? [
            {
              text: 'Suggest tags',
              icon: 'ai' as const,
              unavailable,
              run: (origin: HTMLElement) =>
                void openSuggestTagsDialog(this.surfaces, { modelIds: this.ids() }, origin),
            },
          ]
        : []),
      {
        text: 'Collection',
        icon: 'folder',
        unavailable,
        run: (origin) => this.collections.addToCollection(this.ids(), origin, this.known()),
      },
      {
        text: isUnstar ? 'Remove star' : 'Favourite',
        icon: 'star',
        unavailable,
        run: () => this.setFavourite(!isUnstar),
      },
      {
        text: 'Archive',
        icon: 'reset',
        unavailable: unavailable ?? (this.noneArchivable() ? NONE_ARCHIVABLE : null),
        run: (origin) => this.archive(origin),
      },
    ];
  });

  constructor() {
    const saveSearch = inject(SaveSearch);

    // The menu of a saved search needs to know whether this page changed its filters.
    effect(() => {
      const question = this.address.isChanged() ? this.address.question() : null;

      untracked(() => saveSearch.followChanges(question));
    });

    createResource<string, SelectableModel[]>({
      params: () => this.unread(),
      load: (unread) => {
        const [, ...ids] = JSON.parse(unread) as [number, ...string[]];

        return this.selectedModels.load(ids).pipe(tap((models) => this.selection.remember(models)));
      },
    });

    // Its models belong to the list that was open, so they may not be ticked any more.
    effect(() => {
      if (!this.selection.selecting()) {
        this.selectingAll?.unsubscribe();
      }
    });

    inject(DestroyRef).onDestroy(() => {
      this.selectingAll?.unsubscribe();
      saveSearch.followChanges(null);
    });
  }

  protected choose(action: BarAction, event: Event): void {
    if (!action.unavailable) {
      action.run(event.currentTarget as HTMLElement);
      return;
    }

    // A phone has no room to keep the reason in view: a tap shows it.
    this.toasts.success(action.unavailable);
  }

  protected toggleAll(): void {
    if (this.isAllSelected()) {
      this.selection.selectNone();
      return;
    }

    if (this.sectioned()) {
      this.tickAll(this.sectionIds.data() ?? [], []);
      return;
    }

    const question = this.address.question();

    if (question) {
      this.selectingAll?.unsubscribe();
      this.selectingAll = this.loadModels(catalogueQuery(question), 0, []).subscribe({
        next: (models) =>
          this.tickAll(
            models.map((model) => model.id),
            models,
          ),
        error: () => this.toasts.error('The list didn’t load.'),
      });
    }
  }

  private tickAll(ids: readonly string[], models: readonly SelectableModel[]): void {
    this.selection.selectAll(ids, models);

    if ((this.listCount() ?? 0) > MOST_SELECTED) {
      this.toasts.success(`The first ${MOST_SELECTED} are selected`);
    }
  }

  /** Every model of the list, also those the page doesn't show yet. */
  private loadModels(
    query: CatalogueQuery,
    offset: number,
    before: ModelSummary[],
  ): Observable<ModelSummary[]> {
    const limit = Math.min(MODELS_PER_REQUEST, MOST_SELECTED - offset);

    return this.api.get('/api/v1/catalogue/models', { query: { ...query, offset, limit } }).pipe(
      switchMap((page) => {
        const models = [...before, ...page.items];
        const isDone =
          page.items.length === 0 || models.length >= Math.min(page.total, MOST_SELECTED);

        return isDone ? of(models) : this.loadModels(query, models.length, models);
      }),
    );
  }

  private loadSectionIds(form: 'fits' | 'grams', query: CatalogueQuery): Observable<string[]> {
    const rows: Observable<{ model: { id: string } }[]> =
      form === 'fits'
        ? this.api
            .get('/api/v1/catalogue/fits', { query })
            .pipe(map((fits) => [...fits.fits, ...fits.cannot_judge, ...fits.does_not_fit]))
        : this.api
            .get('/api/v1/catalogue/grams', { query })
            .pipe(
              map((grams) => [...grams.matches, ...grams.no_estimate, ...grams.material_unknown]),
            );

    return rows.pipe(map((found) => [...new Set(found.map((row) => row.model.id))]));
  }

  private ids(): string[] {
    return [...this.selection.ids()];
  }

  private known(): SelectableModel[] {
    return this.selected().filter((model) => model !== null);
  }

  private setFavourite(favourite: boolean): void {
    this.bulk.run({
      action: { kind: 'favourite', favourite },
      modelIds: this.ids(),
      send: (modelIds, idempotencyKey) =>
        this.api.post('/api/v1/library/bulk/favourites', {
          body: { model_ids: modelIds, favourite },
          idempotencyKey,
        }),
    });
  }

  /** Archiving asks nothing, except when some of the models can't be archived now. */
  private archive(origin: HTMLElement): void {
    const printing = new Set(this.printingIds());
    const blocked = this.blockedIds();
    const archivable = this.ids().filter((id) => !blocked.has(id));
    const run = () =>
      this.bulk.run({
        action: { kind: 'archive' },
        modelIds: archivable,
        send: (modelIds, idempotencyKey) =>
          this.api.post('/api/v1/catalogue/archive', {
            body: { model_ids: modelIds, archived: true },
            idempotencyKey,
          }),
        changed: (modelIds) => this.selection.drop(modelIds),
      });

    if (blocked.size === 0) {
      run();
      return;
    }

    const models = this.known().filter((model) => blocked.has(model.id));
    const names = models.filter((model) => printing.has(model.id)).map((model) => model.name);
    const planned = models.filter((model) => !printing.has(model.id)).map((model) => model.name);

    this.surfaces.open<ArchiveSomeDialog, ArchiveSomeData>(ArchiveSomeDialog, {
      kind: 'dialog',
      title: `${blocked.size} of ${this.selection.count()} can’t be archived`,
      origin,
      data: { names, planned, archivable: archivable.length, archive: run },
    });
  }
}
