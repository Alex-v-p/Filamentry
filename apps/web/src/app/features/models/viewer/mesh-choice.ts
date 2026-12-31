import { Signal, computed, linkedSignal } from '@angular/core';

import type { MeshVersion } from '../../../shared/viewer/preview-mesh-source';
import { isTooLarge } from './load-limits';
import type { ModelViewSource } from './view-source';

/** What is known of the full version: it may freeze the page, or it couldn't be shown. */
export type FullVersion = 'fine' | 'heavy' | 'failed';

/**
 * Which version of the mesh the view loads. The full one comes by itself when it is small enough,
 * else when the owner asks for it. After any trouble with it the light one is the way back, so that
 * a mesh that is too much for this device isn't loaded again and again.
 */
export class MeshChoice {
  readonly version: Signal<MeshVersion>;

  readonly fullVersion: Signal<FullVersion>;

  private readonly wanted: ReturnType<typeof linkedSignal<string, MeshVersion | null>>;

  private readonly hasFailed: ReturnType<typeof linkedSignal<string, boolean>>;

  constructor(source: Signal<ModelViewSource>, isSmallDevice: Signal<boolean>) {
    const fileId = computed(() => source().fileId);

    const isHeavy = computed(() => {
      const { full } = source();

      return full !== null && isTooLarge(full, isSmallDevice());
    });

    // Another file starts afresh.
    this.wanted = linkedSignal({ source: fileId, computation: () => null });
    this.hasFailed = linkedSignal({ source: fileId, computation: () => false });

    this.version = computed(() => {
      if (source().full === null) {
        return 'light';
      }

      return this.wanted() ?? (isHeavy() ? 'light' : 'full');
    });

    this.fullVersion = computed(() => {
      if (this.hasFailed()) {
        return 'failed';
      }

      return isHeavy() ? 'heavy' : 'fine';
    });
  }

  openFull(): void {
    this.hasFailed.set(false);
    this.wanted.set('full');
  }

  /** The owner stopped it, or this device couldn't hold it. */
  backToLight(): void {
    this.wanted.set('light');
  }

  fullFailed(): void {
    this.hasFailed.set(true);
    this.backToLight();
  }
}
