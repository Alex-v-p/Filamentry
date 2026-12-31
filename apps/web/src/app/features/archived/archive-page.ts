/** The archive (boards G69 to G72): put a model back, or delete it for good. */
import { Component, computed, inject, signal } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { Observable, of, switchMap } from 'rxjs';

import { ApiClient } from '../../core/api/api-client';
import type { components } from '../../core/api/generated/api';
import { createResource } from '../../core/data/resource';
import { SaveActions } from '../../core/saves/save-actions';
import { Connection } from '../../core/shell/connection';
import { PageChrome } from '../../core/shell/page-chrome';
import { Viewport } from '../../core/shell/viewport';
import { LoadContent, LoadEmpty, LoadSkeleton, LoadState } from '../../shared/ui/feedback';
import { Icon } from '../../shared/ui/icon/icon';
import { ShowMore } from '../../shared/ui/lists/show-more';
import { MenuEntry, Surfaces, openMenu } from '../../shared/ui/surface';
import { Toasts } from '../../shared/ui/toast';
import { ContentsList } from '../library/contents/contents-list';
import { libraryLinks } from '../library/data/library-links';
import { LibraryStore } from '../library/data/library-store';
import type { ModelSummary } from '../library/data/library-types';
import { factsLine } from '../library/tiles/facts-line';
import { ModelPreview } from '../library/tiles/model-preview';
import { shortDate } from '../library/tiles/tile-dates';
import { CannotDelete, CannotDeleteData, PLANNER_REFUSALS } from './cannot-delete';
import { DeleteForGood, DeleteForGoodData } from './delete-for-good';

type BulkAnswer = components['schemas']['BulkAnswer'];

const AT_ONCE = 24;

const MODELS_PER_REQUEST = 200;

@Component({
  selector: 'app-archive-page',
  imports: [
    ContentsList,
    Icon,
    LoadContent,
    LoadEmpty,
    LoadSkeleton,
    LoadState,
    ModelPreview,
    RouterLink,
    ShowMore,
  ],
  templateUrl: './archive-page.html',
  host: { class: 'block' },
})
export class ArchivePage {
  private readonly api = inject(ApiClient);

  private readonly saves = inject(SaveActions);

  private readonly surfaces = inject(Surfaces);

  private readonly router = inject(Router);

  private readonly toasts = inject(Toasts);

  private readonly store = inject(LibraryStore);

  protected readonly viewport = inject(Viewport);

  protected readonly connection = inject(Connection);

  protected readonly allModels = libraryLinks.allModels;

  protected readonly modelLink = libraryLinks.model;

  protected readonly limit = signal(AT_ONCE);

  /** Newest archived first. */
  protected readonly models = createResource<string, ModelSummary[]>({
    params: () => 'archive',
    load: () => this.read([]),
    isEmpty: (models) => models.length === 0,
  });

  protected readonly total = computed(() => this.models.data()?.length ?? 0);

  protected readonly shown = computed(() => (this.models.data() ?? []).slice(0, this.limit()));

  constructor() {
    this.store.open();
    this.store.refreshContents();

    // The route counts the archive under "More", which only a phone has.
    inject(PageChrome).describe(() => (this.viewport.isPhone() ? {} : { destination: 'library' }));
  }

  protected showMore(): void {
    this.limit.update((limit) => limit + AT_ONCE);
  }

  protected factsOf(model: ModelSummary): string {
    if (model.preview_state === 'link_only') {
      return 'Link only';
    }

    return factsLine(model, { state: 'loading' }, { nowMs: Date.now(), context: 'normal' });
  }

  protected archivedOn(model: ModelSummary): string {
    return model.archived_at ? (shortDate(model.archived_at, Date.now()) ?? '') : '';
  }

  protected history(model: ModelSummary): string {
    if (model.print_count === 0) {
      return 'Not printed yet';
    }

    return model.print_count === 1 ? '1 print' : `${model.print_count} prints`;
  }

  protected openMenu(model: ModelSummary, origin: HTMLElement): void {
    const offline = this.connection.isOffline() ? 'Needs a connection' : undefined;
    const entries: MenuEntry[] = [
      { text: 'Open', icon: 'lib', link: libraryLinks.model(model.id) },
      {
        text: 'Put back in the library',
        icon: 'folder',
        unavailable: offline,
        run: () => this.putBack(model),
      },
      'separator',
      {
        text: 'Delete for good',
        icon: 'x',
        danger: true,
        unavailable: offline,
        run: () => this.askToDelete(model, origin),
      },
    ];

    openMenu(this.surfaces, { title: `More for ${model.name}`, origin, entries });
  }

  protected putBack(model: ModelSummary): void {
    if (this.connection.isOffline()) {
      return;
    }

    const doing = `putting back ${model.name}`;

    void this.saves.run<BulkAnswer>({
      doing,
      notDone: `${model.name} isn’t put back.`,
      send: (idempotencyKey) =>
        this.api.post('/api/v1/catalogue/archive', {
          body: { model_ids: [model.id], archived: false },
          idempotencyKey,
        }),
      readStored: (result) => of(result as unknown as BulkAnswer),
      done: (answer) => {
        this.reload();

        const refused = answer?.items.find((item) => item.state === 'refused');

        if (refused) {
          // The subject lets a later success of the same action take this error away.
          this.toasts.error(refused.problem?.detail ?? `${model.name} isn’t put back.`, {
            subject: doing,
          });
          return;
        }

        if (answer && answer.changed === 0) {
          return;
        }

        this.toasts.success(`${model.name} is back in the library`, {
          action: { label: 'Open', run: () => this.open(model.id) },
        });
      },
    });
  }

  protected askToDelete(model: ModelSummary, origin?: HTMLElement): void {
    const path = { model_id: model.id };

    this.api.get('/api/v1/catalogue/models/{model_id}/deletion', { path }).subscribe({
      next: ({ preview, refusal }) => {
        if (refusal) {
          this.surfaces.open<CannotDelete, CannotDeleteData>(CannotDelete, {
            kind: 'dialog',
            title: `${preview.model_name} can’t be deleted yet`,
            origin,
            data: { reason: refusal.detail, isPlanned: PLANNER_REFUSALS.has(refusal.code) },
          });
          return;
        }

        this.surfaces.open<DeleteForGood, DeleteForGoodData>(DeleteForGood, {
          kind: 'dialog',
          title: `Delete “${preview.model_name}” for good?`,
          origin,
          width: 600,
          ignoreOutsideClick: true,
          data: {
            preview,
            deleted: () => {
              this.reload();
              this.toasts.success(`${preview.model_name} is deleted`);
            },
            reopen: () => this.askToDelete(model),
          },
        });
      },
      error: () => this.toasts.error(`${model.name} didn’t load.`),
    });
  }

  private open(modelId: string): void {
    void this.router.navigateByUrl(libraryLinks.model(modelId));
  }

  private reload(): void {
    this.models.reload();
    this.store.refresh();
  }

  private read(before: ModelSummary[]): Observable<ModelSummary[]> {
    const query = { archived_only: true, offset: before.length, limit: MODELS_PER_REQUEST };

    return this.api.get('/api/v1/library/models', { query }).pipe(
      switchMap((page) => {
        const models = [...before, ...page.items];

        if (page.items.length > 0 && models.length < page.total) {
          return this.read(models);
        }

        // ASSUMPTION(archive-order): the list has no order by day of archiving, so it is made here.
        return of(models.sort((a, b) => (b.archived_at ?? '').localeCompare(a.archived_at ?? '')));
      }),
    );
  }
}
