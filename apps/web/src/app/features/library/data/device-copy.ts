/**
 * The models this device loaded last, at most 500, with their pictures: what the library shows
 * when Filamentry can't be reached (D1, "Loading, errors, connection"). Signing out empties it.
 */
import { HttpClient } from '@angular/common/http';
import { DestroyRef, Injectable, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';

import { SessionCache } from '../../../core/data/session-cache';
import { Connection } from '../../../core/shell/connection';
import { DEVICE_STORAGE, StoredLibrary } from './device-storage';
import type { KeptFacts } from './kept-facts';
import type { CatalogueContents, ModelSummary } from './library-types';

export const MOST_MODELS_KEPT = 500;

export function thumbnailUrl(fileId: string): string {
  return `/api/v1/library/files/${fileId}/thumbnail`;
}

@Injectable({ providedIn: 'root' })
export class DeviceCopy {
  private readonly storage = inject(DEVICE_STORAGE);

  private readonly http = inject(HttpClient);

  private readonly connection = inject(Connection);

  private readonly current = signal<StoredLibrary | null>(null);

  /** Raised by signing out, so that nothing read or fetched before it is written back. */
  private generation = 0;

  private work: Promise<void>;

  readonly library = this.current.asReadonly();

  constructor() {
    const unregister = inject(SessionCache).register(() => void this.forget());

    inject(DestroyRef).onDestroy(unregister);
    this.work = this.load();
  }

  /** The newest answer comes first; beyond 500 the oldest go. */
  remember(
    models: ModelSummary[],
    contents: CatalogueContents | null,
    tags: Record<string, string>,
  ): Promise<void> {
    const generation = this.generation;

    this.work = this.work.then(async () => {
      if (generation !== this.generation) {
        return;
      }

      const previous = this.current();
      const fresh = new Set(models.map((model) => model.id));
      const older = (previous?.models ?? []).filter((model) => !fresh.has(model.id));
      const library: StoredLibrary = {
        models: [...models, ...older].slice(0, MOST_MODELS_KEPT),
        grams: previous?.grams,
        facts: previous?.facts,
        contents: contents ?? previous?.contents ?? null,
        tags: { ...previous?.tags, ...tags },
        savedAt: Date.now(),
      };

      this.current.set(library);
      await this.storage.write(library);
      await this.keepPictures(library.models, generation);
    });

    return this.work;
  }

  /** The grams of the facts that arrived; null takes an earlier total away. */
  rememberGrams(totals: ReadonlyMap<string, string | null>): void {
    this.work = this.work.then(async () => {
      const previous = this.current();

      if (!previous) {
        return;
      }

      const grams = { ...previous.grams };

      for (const [modelId, total] of totals) {
        if (total === null) {
          delete grams[modelId];
        } else {
          grams[modelId] = total;
        }
      }

      if (JSON.stringify(grams) !== JSON.stringify(previous.grams ?? {})) {
        const library = { ...previous, grams };

        this.current.set(library);
        await this.storage.write(library);
      }
    });
  }

  /** Changes what is kept about filament, also before the first list arrived. */
  keepFacts(change: (facts: KeptFacts) => KeptFacts): void {
    const generation = this.generation;

    this.work = this.work.then(async () => {
      if (generation !== this.generation) {
        return;
      }

      const previous = this.current() ?? {
        models: [],
        contents: null,
        tags: {},
        savedAt: Date.now(),
      };
      const facts = change(previous.facts ?? {});

      if (JSON.stringify(facts) !== JSON.stringify(previous.facts ?? {})) {
        const library = { ...previous, facts };

        this.current.set(library);
        await this.storage.write(library);
      }
    });
  }

  /** For a model that left the library here, such as one that was archived. */
  drop(modelId: string): void {
    this.work = this.work.then(async () => {
      const previous = this.current();

      if (previous) {
        const models = previous.models.filter((model) => model.id !== modelId);
        const library = { ...previous, models };

        this.current.set(library);
        await this.storage.write(library);
      }
    });
  }

  /** A picture from the copy, or null. */
  preview(fileId: string): Promise<Blob | null> {
    return this.storage.readPreview(fileId);
  }

  forget(): Promise<void> {
    this.generation++;
    this.current.set(null);
    this.connection.keptFrom(null);
    this.work = this.work.then(() => this.storage.clear());

    return this.work;
  }

  private async load(): Promise<void> {
    const generation = this.generation;
    const stored = await this.storage.read();

    if (generation === this.generation && stored) {
      this.current.set(stored);
      this.connection.keptFrom(stored.savedAt);
    }
  }

  private async keepPictures(models: ModelSummary[], generation: number): Promise<void> {
    const wanted = new Set(models.flatMap((model) => model.preview_file_id ?? []));

    await this.storage.keepPreviews(wanted);

    for (const fileId of wanted) {
      if (generation !== this.generation) {
        return;
      }

      if (await this.storage.readPreview(fileId)) {
        continue;
      }

      try {
        const url = thumbnailUrl(fileId);
        const picture = await firstValueFrom(this.http.get(url, { responseType: 'blob' }));

        await this.storage.writePreview(fileId, picture);
      } catch {
        // Without its picture the model still shows; the next answer tries again.
      }
    }
  }
}
