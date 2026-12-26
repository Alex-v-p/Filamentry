/**
 * New models don't move what someone looks at: "Show them" puts them on top (board G65.8), whether
 * a folder import added them or another device did. While an import runs on the whole library,
 * "Adding models, 40 of 212" stands above it.
 */
import { DOCUMENT } from '@angular/common';
import {
  Component,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  inject,
  input,
  signal,
} from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { Polling } from '../../../core/data/poller';
import { focusPageTitle } from '../../../core/shell/page-title-focus';
import { Button } from '../../../shared/ui/button/button';
import { Toasts } from '../../../shared/ui/toast';
import { LibraryStore } from '../data/library-store';

const REFRESH_MS = 30_000;

@Component({
  selector: 'app-import-progress',
  imports: [Button],
  host: { class: 'block empty:hidden' },
  template: `
    @if (runningImport() || newModels() > 0) {
      <div class="panel row g12 wrap mb-5 px-4 py-3" role="status">
        @if (runningImport()) {
          <span class="spin" aria-hidden="true"></span>
        }

        <span class="grow">
          @if (runningImport(); as running) {
            <span class="b block">Adding models, {{ running.done }} of {{ running.total }}</span>
          }

          @if (newModels() > 0) {
            <span class="s m block">
              {{ newModels() }} new {{ newModels() === 1 ? 'model is' : 'models are' }} ready.
            </span>
          }
        </span>

        @if (newModels() > 0) {
          <button appButton small [busy]="isShowing()" (click)="show()">Show them</button>
        }
      </div>
    }
  `,
})
export class ImportProgress {
  /** All models without words or filters: the only list that the contents list also counts. */
  readonly isWholeLibrary = input.required<boolean>();

  private readonly api = inject(ApiClient);

  private readonly store = inject(LibraryStore);

  private readonly toasts = inject(Toasts);

  private readonly document = inject(DOCUMENT);

  private readonly injector = inject(Injector);

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  private readonly poller = inject(Polling).watch('import-progress', {
    load: () => this.api.get('/api/v1/imports/progress'),
    intervalMs: REFRESH_MS,
    // The count of the library says how many of them are ready.
    onData: (progress) => this.follow(!!progress),
  });

  protected readonly runningImport = computed(() =>
    this.isWholeLibrary() ? (this.poller.data() ?? null) : null,
  );

  protected readonly isShowing = signal(false);

  protected readonly newModels = computed(() => {
    const list = this.store.list.data();

    if (this.store.isOffline() || !list) {
      return 0;
    }

    // An import reloads the contents list, not the list, so its models show in that count first.
    const all = this.store.contents()?.counts.all_models;

    if (this.isWholeLibrary() && this.store.imports() !== 'none' && all !== undefined) {
      return Math.max(list.waiting, all - list.total);
    }

    return list.waiting;
  });

  protected show(): void {
    this.isShowing.set(true);

    this.store.showNewest(this.newModels()).subscribe({
      next: (firstOnTop) => {
        this.isShowing.set(false);
        this.focusAfterShowing(firstOnTop);
      },
      error: () => {
        this.isShowing.set(false);
        this.toasts.error('The new models didn’t load.', {
          action: { label: 'Try again', run: () => this.show() },
        });
      },
    });
  }

  /** The pressed button goes: the first model put on top takes the focus, else the title. */
  private focusAfterShowing(modelId: string | null): void {
    afterNextRender(
      () => {
        const focused = this.document.activeElement;

        // Not when the owner moved on to something else meanwhile.
        if (focused !== this.document.body && !this.element.contains(focused)) {
          return;
        }

        const link = modelId
          ? this.document.querySelector<HTMLElement>(`[data-model-link="${modelId}"]`)
          : null;

        if (link) {
          link.focus({ preventScroll: true });
        } else {
          focusPageTitle(this.document, { preventScroll: true });
        }
      },
      { injector: this.injector },
    );
  }

  private follow(isRunning: boolean): void {
    const wasRunning = this.store.imports() === 'running';

    if (isRunning) {
      this.store.imports.set('running');
    } else if (wasRunning) {
      this.store.imports.set('ended');
    }

    // Once more when it ended, for the models of its last seconds.
    if (isRunning || wasRunning) {
      this.store.contentsList.reload();
    }
  }
}
