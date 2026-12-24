/**
 * "Adding models, 40 of 212": a folder import runs. New models don't move what someone looks at;
 * "Show them" puts them on top, also after the import ended (board G65.8).
 */
import { Component, computed, inject, signal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { Polling } from '../../../core/data/poller';
import { Button } from '../../../shared/ui/button/button';
import { Toasts } from '../../../shared/ui/toast';
import { LibraryStore } from '../data/library-store';

const REFRESH_MS = 30_000;

@Component({
  selector: 'app-import-progress',
  imports: [Button],
  host: { class: 'block empty:hidden' },
  template: `
    @if (progress() || hasWaiting()) {
      <div class="panel row g12 wrap mb-5 px-4 py-3" role="status">
        @if (progress()) {
          <span class="spin" aria-hidden="true"></span>
        }

        <span class="grow">
          @if (progress(); as running) {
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
  private readonly api = inject(ApiClient);

  private readonly store = inject(LibraryStore);

  private readonly toasts = inject(Toasts);

  private readonly poller = inject(Polling).watch('import-progress', {
    load: () => this.api.get('/api/v1/imports/progress'),
    intervalMs: REFRESH_MS,
    // The count of the library says how many of them are ready.
    onData: (progress) => this.follow(!!progress),
  });

  protected readonly progress = computed(() => this.poller.data() ?? null);

  protected readonly isShowing = signal(false);

  protected readonly newModels = computed(() => {
    const all = this.store.contents()?.counts.all_models;
    const listed = this.store.list.data()?.total;

    if (this.store.isOffline() || all === undefined || listed === undefined) {
      return 0;
    }

    return Math.max(0, all - listed);
  });

  protected readonly hasWaiting = computed(
    () => this.store.imports() !== 'none' && this.newModels() > 0,
  );

  protected show(): void {
    this.isShowing.set(true);

    this.store.showNewest(this.newModels()).subscribe({
      next: () => this.isShowing.set(false),
      error: () => {
        this.isShowing.set(false);
        this.toasts.error('The new models didn’t load.', {
          action: { label: 'Try again', run: () => this.show() },
        });
      },
    });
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
