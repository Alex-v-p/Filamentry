/** The picture of a model, or the words that say why there is none. */
import {
  Component,
  DestroyRef,
  computed,
  effect,
  inject,
  input,
  linkedSignal,
  signal,
  untracked,
} from '@angular/core';

import { Icon } from '../../../shared/ui/icon/icon';
import { DeviceCopy, thumbnailUrl } from '../data/device-copy';
import { LibraryStore } from '../data/library-store';
import type { ModelSummary } from '../data/library-types';
import { PREVIEW_WORDS } from './facts-line';

type Shown = Pick<ModelSummary, 'preview_state' | 'preview_file_id'>;

@Component({
  selector: 'app-model-preview',
  imports: [Icon],
  host: { class: 'block size-full' },
  template: `
    @if (source(); as src) {
      <img [src]="src" alt="" loading="lazy" (error)="failed()" />
    } @else {
      <span class="s flex size-full flex-col items-center justify-center gap-2 p-4 text-center">
        <app-icon [name]="model().preview_state === 'link_only' ? 'link' : 'file'" [size]="26" />

        @if (words(); as text) {
          <span>{{ text }}</span>
        }
      </span>
    }
  `,
})
export class ModelPreview {
  readonly model = input.required<Shown>();

  private readonly store = inject(LibraryStore);

  private readonly copy = inject(DeviceCopy);

  private readonly fileId = computed(() =>
    this.model().preview_state === 'ready' ? this.model().preview_file_id : null,
  );

  /** A picture that doesn't load is asked for once more. */
  private readonly errors = linkedSignal({ source: this.fileId, computation: () => 0 });

  private readonly kept = signal<string | null>(null);

  protected readonly source = computed(() => {
    const fileId = this.fileId();

    if (!fileId || this.errors() > 1) {
      return null;
    }

    if (this.store.isOffline()) {
      return this.kept();
    }

    return this.errors() === 0 ? thumbnailUrl(fileId) : `${thumbnailUrl(fileId)}?again=1`;
  });

  protected readonly words = computed(() => {
    const state = this.model().preview_state;

    if (state !== 'ready') {
      return PREVIEW_WORDS[state];
    }

    return this.errors() > 1 ? PREVIEW_WORDS.failed : null;
  });

  constructor() {
    let objectUrl: string | null = null;
    const release = () => {
      if (objectUrl) {
        URL.revokeObjectURL(objectUrl);
        objectUrl = null;
      }
    };

    effect(() => {
      const fileId = this.fileId();

      if (!fileId || !this.store.isOffline()) {
        return;
      }

      untracked(() => {
        void this.copy.preview(fileId).then((picture) => {
          release();
          objectUrl = picture ? URL.createObjectURL(picture) : null;
          this.kept.set(objectUrl);
        });
      });
    });

    inject(DestroyRef).onDestroy(release);
  }

  protected failed(): void {
    this.errors.update((count) => count + 1);
  }
}
