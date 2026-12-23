import { Component, inject, signal } from '@angular/core';
import { Router } from '@angular/router';

import { ApiProblem } from '../../core/api/problem';
import { Icon } from '../../shared/ui/icon/icon';
import {
  PickListState,
  SurfaceOpener,
  Surfaces,
  Tooltip,
  UnsavedChanges,
  confirmDelete,
  openMenu,
  openPickList,
  protectChanges,
} from '../../shared/ui/surface';
import { Toasts } from '../../shared/ui/toast';
import { ChoicesData, ChoicesDemo, FiltersDemo, SuggestionDemo } from './surfaces-patterns-content';
import {
  COLLECTIONS,
  COLOUR_FILTER,
  DELETE_FILES,
  MATERIALS,
  MATERIAL_FILTER,
  OFFLINE_MENU,
  PLANNED_MENU,
  SORT_MENU,
  SPOOLS,
  VERSIONS_MENU,
  archivedMenu,
  modelMenu,
} from './surfaces-patterns-data';
import { WHEN_MENU } from './surfaces-patterns-dates';
import {
  CollectionData,
  CollectionDemo,
  CollectionStepDemo,
  EstimateDemo,
  WeighData,
  WeighDemo,
} from './surfaces-patterns-forms';
import { SurfacePreview, previewOf } from './surface-preview';
import { SurfacesPatternsToasts } from './surfaces-patterns-toasts';

const NOWHERE = null as unknown as HTMLElement;

const NOTHING = () => undefined;

const SPOOLS_FAILED = 'The spools didn’t load';

const FILES_IN_USE = new ApiProblem({
  kind: 'problem',
  status: 409,
  code: 'files_in_use',
  detail: 'Fan guard is printing now.',
});

/** Every state of the shared surfaces pieces, to compare with the design boards. Development only. */
@Component({
  selector: 'app-surfaces-patterns',
  imports: [Icon, SurfacePreview, SurfacesPatternsToasts, Tooltip],
  templateUrl: './surfaces-patterns.html',
})
export class SurfacesPatterns {
  protected readonly surfaces = inject(Surfaces);

  protected readonly toasts = inject(Toasts);

  protected readonly material = signal('PETG');

  protected readonly spool = signal('Black B');

  protected readonly minutes = signal('10');

  protected readonly files = signal(['Fan guard', 'Spool hub adapter', 'Cable clip']);

  /* Standing in the page, as on the boards. */

  protected readonly previews = {
    model: previewOf((surfaces) => this.openModelMenu(NOWHERE, surfaces)),
    sort: previewOf((surfaces) => this.openSort(NOWHERE, surfaces)),
    when: previewOf((surfaces) => this.openWhen(NOWHERE, surfaces)),
    planned: previewOf((surfaces) => this.openEntries('More', PLANNED_MENU, NOWHERE, surfaces)),
    archived: previewOf((surfaces) =>
      this.openEntries('More', archivedMenu(NOTHING), NOWHERE, surfaces),
    ),
    versions: previewOf((surfaces) => this.openEntries('More', VERSIONS_MENU, NOWHERE, surfaces)),
    offline: previewOf((surfaces) => this.openEntries('More', OFFLINE_MENU, NOWHERE, surfaces)),
    materialFilter: previewOf((surfaces) => this.openChoices('Material', NOWHERE, surfaces)),
    colourFilter: previewOf((surfaces) => this.openChoices('Colour', NOWHERE, surfaces)),
    suggestion: previewOf((surfaces) => this.openSuggestion(NOWHERE, surfaces)),
    materials: previewOf((surfaces) => this.openMaterials(NOWHERE, surfaces)),
    spools: previewOf((surfaces) => this.openSpools(NOWHERE, surfaces)),
    collections: previewOf((surfaces) => this.openCollections(NOWHERE, surfaces)),
    loading: previewOf((surfaces) =>
      this.openState({ status: 'loading', overdue: SPOOLS_FAILED }, NOWHERE, surfaces),
    ),
    failed: previewOf((surfaces) =>
      this.openState({ status: 'failed', text: SPOOLS_FAILED }, NOWHERE, surfaces),
    ),
    drawer: previewOf((surfaces) => this.openWeigh('works', NOWHERE, surfaces)),
    drawerChanged: previewOf((surfaces) => this.openWeigh('gets no answer', NOWHERE, surfaces)),
    drawerFailed: previewOf((surfaces) => this.openWeigh('got no answer', NOWHERE, surfaces)),
    dialog: previewOf((surfaces) => this.openNewCollection(NOWHERE, surfaces, 'Garden')),
    delete: previewOf((surfaces) => this.openDelete(NOWHERE, surfaces)),
    filters: previewOf((surfaces) => this.openFilters(NOWHERE, surfaces)),
  };

  private readonly unsaved = inject(UnsavedChanges);

  private readonly router = inject(Router);

  constructor() {
    protectChanges(() =>
      this.minutes() === '10'
        ? null
        : 'You changed the time to swap a plate. New plans keep using the old time.',
    );
  }

  protected openModelMenu(origin: HTMLElement, surfaces: SurfaceOpener = this.surfaces): void {
    openMenu(surfaces, {
      title: 'More for Split Ethernet sleeve',
      origin,
      entries: modelMenu(() =>
        this.toasts.success('Split Ethernet sleeve archived', {
          action: {
            label: 'Undo',
            run: () => this.toasts.success('Split Ethernet sleeve is back in the library'),
          },
          about: origin,
        }),
      ),
    });
  }

  protected openSort(origin: HTMLElement, surfaces: SurfaceOpener = this.surfaces): void {
    openMenu(surfaces, { title: 'Sort and view', entries: SORT_MENU, origin, width: 270 });
  }

  protected openWhen(origin: HTMLElement, surfaces: SurfaceOpener = this.surfaces): void {
    openMenu(surfaces, { title: 'When', entries: WHEN_MENU, origin, width: 300 });
  }

  protected openVersions(origin: HTMLElement): void {
    this.openEntries('More for Fan guard', VERSIONS_MENU, origin);
  }

  protected openChoices(
    title: 'Material' | 'Colour',
    origin: HTMLElement,
    surfaces: SurfaceOpener = this.surfaces,
  ): void {
    surfaces.open<ChoicesDemo, ChoicesData>(ChoicesDemo, {
      kind: 'popover',
      title,
      origin,
      data: title === 'Material' ? MATERIAL_FILTER : COLOUR_FILTER,
    });
  }

  protected openSuggestion(origin: HTMLElement, surfaces: SurfaceOpener = this.surfaces): void {
    surfaces.open(SuggestionDemo, {
      kind: 'popover',
      title: 'Suggested tag: two halves',
      origin,
      width: 340,
    });
  }

  protected openMaterials(origin: HTMLElement, surfaces: SurfaceOpener = this.surfaces): void {
    const list = openPickList(surfaces, {
      title: 'Material',
      origin,
      state: signal(MATERIALS),
      chosen: this.material(),
    });

    void list.closed?.then((result) => {
      if (result && 'picked' in result) {
        this.material.set(result.picked);
      }
    });
  }

  protected openSpools(origin: HTMLElement, surfaces: SurfaceOpener = this.surfaces): void {
    openPickList(surfaces, {
      title: 'Spool',
      origin,
      state: signal(SPOOLS),
      chosen: 'black-b',
      searchable: true,
    });
  }

  protected openCollections(origin: HTMLElement, surfaces: SurfaceOpener = this.surfaces): void {
    openPickList(surfaces, {
      title: 'Collection',
      origin,
      state: signal(COLLECTIONS),
      create: {
        nothingFound: (typed) => `No collection called “${typed}”`,
        label: (typed) => `Create “${typed}”`,
      },
    });
  }

  /** Loads for a second, fails, and works after "Try again". */
  protected openSlowSpools(origin: HTMLElement): void {
    const loading: PickListState<string> = { status: 'loading', overdue: SPOOLS_FAILED };
    const state = signal<PickListState<string>>(loading);
    const answer = (next: PickListState<string>) => setTimeout(() => state.set(next), 1_000);

    openPickList(this.surfaces, {
      title: 'Spool',
      origin,
      state,
      retry: () => {
        state.set(loading);
        answer(SPOOLS);
      },
    });

    answer({ status: 'failed', text: SPOOLS_FAILED });
  }

  protected openWeigh(
    saving: WeighData['saving'],
    origin: HTMLElement,
    surfaces: SurfaceOpener = this.surfaces,
  ): void {
    surfaces.open<WeighDemo, WeighData, string>(WeighDemo, {
      kind: 'drawer',
      title: 'Weigh a spool',
      origin,
      address: { weigh: 'black-b' },
      data: { saving, start: saving === 'works' ? '356' : '350' },
    });
  }

  protected openNewCollection(
    origin: HTMLElement,
    surfaces: SurfaceOpener = this.surfaces,
    name = '',
  ): void {
    surfaces.open<CollectionDemo, CollectionData>(CollectionDemo, {
      kind: 'dialog',
      title: 'New collection',
      origin,
      data: { name },
    });
  }

  protected openEstimate(origin: HTMLElement): void {
    this.surfaces.open(EstimateDemo, {
      kind: 'drawer',
      title: 'Estimate for a plate',
      origin,
      address: { estimate: 'plate' },
    });
  }

  protected openCollectionStep(origin: HTMLElement): void {
    this.surfaces.open(CollectionStepDemo, {
      kind: 'dialog',
      title: 'Add to a collection',
      origin,
    });
  }

  /** A closing row under the options (P12.29). */
  protected openNoOwnSpool(origin: HTMLElement): void {
    openPickList(this.surfaces, {
      title: 'Spool',
      origin,
      state: signal(SPOOLS),
      closing: {
        text: 'No spool of your own fits.',
        detail: 'The sample spools aren’t offered.',
        actionLabel: 'Add spool',
        run: () => this.toasts.success('Add spool chosen'),
      },
    });
  }

  /** The first try is refused. */
  protected openDelete(origin: HTMLElement, surfaces: SurfaceOpener = this.surfaces): void {
    let tries = 0;

    confirmDelete(surfaces, {
      ...DELETE_FILES,
      origin,
      run: () =>
        new Promise((resolve, reject) => {
          tries += 1;
          setTimeout(() => (tries === 1 ? reject(FILES_IN_USE) : resolve(undefined)), 1_000);
        }),
    });
  }

  protected openFilters(origin: HTMLElement, surfaces: SurfaceOpener = this.surfaces): void {
    surfaces.open(FiltersDemo, { kind: 'popover', title: 'Filters', origin });
  }

  protected openArchivedMenu(file: string, origin: HTMLElement): void {
    const remove = () =>
      confirmDelete(this.surfaces, {
        title: `Delete “${file}” for good?`,
        names: [],
        consequence: 'Prints keep the name. This can’t be undone.',
        keep: 'Keep it in the archive',
        delete: 'Delete for good',
        origin,
        run: async () => this.files.update((files) => files.filter((other) => other !== file)),
      });

    this.openEntries(file, archivedMenu(remove), origin);
  }

  protected typeMinutes(event: Event): void {
    this.minutes.set((event.target as HTMLInputElement).value);
  }

  protected async leave(): Promise<void> {
    if (await this.unsaved.confirmLeaving()) {
      this.minutes.set('10');
      await this.router.navigateByUrl('/patterns/lists');
    }
  }

  private openState(
    state: PickListState<string>,
    origin: HTMLElement,
    surfaces: SurfaceOpener,
  ): void {
    openPickList(surfaces, { title: 'Spool', origin, state: signal(state) });
  }

  private openEntries(
    title: string,
    entries: typeof SORT_MENU,
    origin: HTMLElement,
    surfaces: SurfaceOpener = this.surfaces,
  ): void {
    openMenu(surfaces, { title, entries, origin });
  }
}
