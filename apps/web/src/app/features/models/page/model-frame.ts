import { Component, DestroyRef, effect, inject, signal, untracked } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { ActivatedRoute, NavigationEnd, Router } from '@angular/router';
import { filter } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { PageChrome } from '../../../core/shell/page-chrome';
import { PrintResultForms } from '../../../shared/prints/result-form/print-result-forms';
import { SurfaceHistory, SurfaceRef, Surfaces } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { openAddRevision } from '../adding/open-add-revision';
import { CompareView } from '../compare-view/compare-view';
import { ModelDrawer, ModelPageKind, modelAddress } from '../data/model-address';
import { modelLinks } from '../data/model-links';
import { ModelStore } from '../data/model-store';
import { openEditModel } from '../edit/edit-drawer';
import { openAddFiles } from '../files/open-add-files';
import { openFit } from '../fit/fit-drawer';
import { HistoryPage } from '../history/history-page';
import { openOnePrint } from '../history/print-drawer';
import { openPrintAgain } from '../print-again/open-print-again';
import { PrintMemory } from '../print-again/print-memory';
import { ModelPage } from './model-page';

interface OpenDrawer {
  key: string;

  ref: SurfaceRef<unknown> | null;
}

/**
 * Stays while the address moves between the model page, its print history, Compare and their
 * drawers. A drawer has its own address, so Back closes it and reload keeps it.
 */
@Component({
  selector: 'app-model-frame',
  imports: [CompareView, HistoryPage, ModelPage],
  providers: [ModelStore],
  template: `
    @switch (view()) {
      @case ('history') {
        <app-history-page />
      }

      @case ('compare') {
        <app-compare-view />
      }

      @default {
        <app-model-page />
      }
    }
  `,
})
export class ModelFrame {
  protected readonly view = signal<ModelPageKind>('model');

  private readonly store = inject(ModelStore);

  private readonly api = inject(ApiClient);

  private readonly route = inject(ActivatedRoute);

  private readonly router = inject(Router);

  private readonly surfaces = inject(Surfaces);

  private readonly history = inject(SurfaceHistory);

  private readonly toasts = inject(Toasts);

  private readonly results = inject(PrintResultForms);

  private readonly printMemory = inject(PrintMemory);

  private readonly drawer = signal<ModelDrawer | null>(null);

  private open: OpenDrawer | null = null;

  private wasOpenedInApp = false;

  private hasSaidRevisionIsGone = false;

  constructor() {
    inject(PageChrome).describe(() => {
      const name = this.store.data()?.model.name ?? 'Model';

      if (this.view() === 'model') {
        return { title: name };
      }

      const up = modelLinks.model(this.store.modelId() ?? '');

      return { title: this.view() === 'history' ? 'Print history' : 'Compare', up };
    });

    this.router.events
      .pipe(
        filter((event) => event instanceof NavigationEnd),
        takeUntilDestroyed(),
      )
      .subscribe(() => this.follow());

    this.follow();

    effect(() => {
      const id = this.store.modelId();

      if (id) {
        untracked(() => this.markOpened(id));
      }
    });

    effect(() => {
      const drawer = this.drawer();

      untracked(() => this.show(drawer));
    });

    effect(() => {
      if (this.store.data()?.rev_missing && !this.hasSaidRevisionIsGone) {
        this.hasSaidRevisionIsGone = true;
        untracked(() => this.toasts.success('That revision isn’t there any more'));
      }
    });

    // Print again stored something, also when its answer came after the drawer was closed.
    const storedBefore = this.printMemory.stored();

    effect(() => {
      if (this.printMemory.stored() !== storedBefore) {
        untracked(() => this.store.reload());
      }
    });

    inject(DestroyRef).onDestroy(() => this.closeDrawer());
  }

  private follow(): void {
    const child = this.route.snapshot.firstChild;
    // The empty path of this route inherits `:id` from the one above it.
    const id = this.route.snapshot.paramMap.get('id');

    if (!child || !id) {
      return;
    }

    // `ModelRoute` replaces this frame: what is still being saved here keeps its own model.
    if (this.store.modelId() && this.store.modelId() !== id) {
      return;
    }

    const address = modelAddress(child);
    const navigation = this.router.currentNavigation() ?? this.router.lastSuccessfulNavigation();

    this.wasOpenedInApp = !!navigation?.previousNavigation;
    this.store.modelId.set(id);

    // A drawer lies over the page that is there, and doesn't change it.
    if (!address.drawer) {
      this.view.set(address.page);
    }

    // On the history page `rev` is a filter, not the revision in view.
    if (this.view() === 'model' && (!address.drawer || address.revisionId)) {
      this.store.revisionId.set(address.revisionId);
    }

    this.drawer.set(address.drawer);
  }

  private show(drawer: ModelDrawer | null): void {
    const key = drawer ? JSON.stringify(drawer) : null;

    if (key === (this.open?.key ?? null)) {
      return;
    }

    this.closeDrawer();

    if (!drawer) {
      return;
    }

    const opened: OpenDrawer = { key: key!, ref: null };

    this.open = opened;
    this.openDrawer(drawer, opened);
  }

  private openDrawer(drawer: ModelDrawer, opened: OpenDrawer): void {
    if (drawer.kind === 'change-print') {
      void this.changePrint(drawer.printId, opened);
      return;
    }

    opened.ref = this.surfaceFor(drawer);

    if (opened.ref) {
      opened.ref.beforeClosed(() => this.leaveAddress(opened));
    } else {
      // If the drawer cannot open, clear its address and keep the model visible.
      void this.leaveAddress(opened);
    }
  }

  private surfaceFor(
    drawer: Exclude<ModelDrawer, { kind: 'change-print' }>,
  ): SurfaceRef<unknown> | null {
    const store = this.store;
    const modelId = store.modelId()!;

    switch (drawer.kind) {
      case 'edit':
        return openEditModel(this.surfaces, { store });
      case 'fit':
        return openFit(this.surfaces, { store, revisionId: drawer.revisionId });
      case 'one-print':
        return openOnePrint(this.surfaces, { store, printId: drawer.printId });
      case 'add-revision':
        return openAddRevision(this.surfaces, {
          modelId,
          partId: store.data()?.model.only_part_id ?? null,
        });
      case 'add-files':
        return openAddFiles(this.surfaces, { modelId, revisionId: null });
      case 'print-again':
        return openPrintAgain(this.surfaces, {
          modelId,
          query: modelAddress(this.route.snapshot.firstChild!).query,
        });
    }
  }

  private async changePrint(printId: string, opened: OpenDrawer): Promise<void> {
    const origin = document.activeElement as HTMLElement;

    await this.results.open({ use: 'change', printId }, origin);
    this.store.reload();
    await this.leaveAddress(opened);
  }

  private closeDrawer(): void {
    const opened = this.open;

    this.open = null;
    opened?.ref?.close();
  }

  /** Closed by its own buttons: the address still names it, so leave it. */
  private async leaveAddress(opened: OpenDrawer): Promise<void> {
    if (this.open !== opened) {
      return;
    }

    this.open = null;
    this.drawer.set(null);

    if (this.wasOpenedInApp) {
      await this.history.moveBy(-1);
      return;
    }

    await this.router.navigate([modelLinks.model(this.store.modelId()!)], { replaceUrl: true });
  }

  private markOpened(modelId: string): void {
    // Only "Recently opened" depends on it, so a failure says nothing.
    this.api
      .post('/api/v1/library/models/{model_id}/opened', { path: { model_id: modelId } })
      .subscribe({ error: () => undefined });
  }
}
