/** The picture of a model, or the words that say why there is none. */
import {
  Component,
  DestroyRef,
  ElementRef,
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
import { LibraryFacts } from '../data/library-facts';
import { LibraryStore } from '../data/library-store';
import type { ModelSummary } from '../data/library-types';
import { PREVIEW_WORDS } from './facts-line';

type Shown = Pick<ModelSummary, 'id' | 'preview_state' | 'preview_file_id'>;

@Component({
  selector: 'app-model-preview',
  imports: [Icon],
  host: { class: '@container block size-full' },
  template: `
    @if (source(); as src) {
      <img [src]="src" alt="" loading="lazy" (load)="loaded(src)" (error)="failed()" />
    } @else {
      <span class="s flex size-full flex-col items-center justify-center gap-2 p-4 text-center">
        <app-icon [name]="model().preview_state === 'link_only' ? 'link' : 'file'" [size]="26" />

        @if (words(); as text) {
          <!-- A small thumbnail has no room for the words; they are still read out. -->
          <span class="@max-[139px]:sr-only">{{ text }}</span>
        }
      </span>
    }
  `,
})
export class ModelPreview {
  readonly model = input.required<Shown>();

  private readonly store = inject(LibraryStore);

  private readonly copy = inject(DeviceCopy);

  private readonly libraryFacts = inject(LibraryFacts);

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  private readonly modelId = computed(() => this.model().id);

  private readonly facts = this.libraryFacts.of(this.modelId);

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

    if (state === 'making') {
      return this.makingWords();
    }

    if (state !== 'ready') {
      return PREVIEW_WORDS[state];
    }

    return this.errors() > 1 ? PREVIEW_WORDS.failed : null;
  });

  /**
   * A preview job can still be queued after the file was read. Only an explicit failure
   * from the server (or an image that won't load) gets the failure message.
   */
  private makingWords(): string | null {
    const state = this.facts();
    const files = state.state === 'ready' ? state.facts.files : null;

    if (files?.state !== 'ready') {
      return null;
    }

    return files.value?.is_being_added ? PREVIEW_WORDS.making : 'Preview pending';
  }

  constructor() {
    effect((onCleanup) => {
      const modelId = this.modelId();

      if (this.model().preview_state === 'making') {
        onCleanup(untracked(() => this.libraryFacts.watch(modelId, this.element)));
      }
    });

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

  protected loaded(source: string): void {
    const fileId = this.fileId();

    if (fileId && !this.store.isOffline() && source === this.source()) {
      void this.copy.rememberPicture(fileId, this.errors() > 0);
    }
  }
}
