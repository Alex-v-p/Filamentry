/**
 * The models this device loaded last, at most 500, with their pictures: what the library shows
 * when Filamentry can't be reached (D1, "Loading, errors, connection"). Signing out empties it.
 */
import { HttpClient } from '@angular/common/http';
import { DestroyRef, Injectable, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';

import { SessionCache } from '../../../core/data/session-cache';
import { Connection } from '../../../core/shell/connection';
import { PRINTER_STATUS_SOURCE } from '../../../core/shell/shell-sources';
import { markDeviceCopy } from './clear-device-copy';
import { DEVICE_STORAGE, StoredLibrary } from './device-storage';
import type { KeptFacts } from './kept-facts';
import type { CatalogueContents, ModelFacts, ModelSummary, SavedSearch } from './library-types';
import { withAnswer } from './tile-facts';

export const MOST_MODELS_KEPT = 500;

export function thumbnailUrl(fileId: string): string {
  return `/api/v1/library/files/${fileId}/thumbnail`;
}

/** The tile facts of the models that stay in the copy. */
function keptTiles(
  tiles: StoredLibrary['tiles'],
  fresh: readonly ModelSummary[],
  older: readonly ModelSummary[],
): StoredLibrary['tiles'] {
  const kept = [...fresh, ...older].slice(0, MOST_MODELS_KEPT);

  return Object.fromEntries(
    kept.flatMap((model) => (tiles?.[model.id] ? [[model.id, tiles[model.id]]] : [])),
  );
}

@Injectable({ providedIn: 'root' })
export class DeviceCopy {
  private readonly storage = inject(DEVICE_STORAGE);

  private readonly http = inject(HttpClient);

  private readonly connection = inject(Connection);

  private readonly printer = inject(PRINTER_STATUS_SOURCE);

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

    // Taken now: the work ahead in the queue, such as fetching pictures, can take a while.
    const savedAt = Date.now();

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
        tiles: keptTiles(previous?.tiles, models, older),
        facts: previous?.facts,
        contents: contents ?? previous?.contents ?? null,
        tags: { ...previous?.tags, ...tags },
        searches: previous?.searches,
        demoClockOffsetMs: this.printer.lastSeen?.()?.clockOffsetMs ?? previous?.demoClockOffsetMs,
        savedAt,
      };

      this.current.set(library);
      await this.storage.write(library);
      markDeviceCopy();
      await this.keepPictures(library.models, generation);
    });

    return this.work;
  }

  /** Before the first list arrived there is nothing to keep them with; the next answer does. */
  rememberSearches(searches: SavedSearch[]): void {
    const generation = this.generation;

    this.work = this.work.then(async () => {
      const previous = this.current();

      if (generation !== this.generation || !previous) {
        return;
      }

      const library = { ...previous, searches };

      this.current.set(library);
      await this.storage.write(library);
    });
  }

  /**
   * What just arrived for the tiles, so that they still say it after a reload without the server,
   * and the complete totals of grams among it; an incomplete total takes an earlier one away.
   */
  rememberFacts(answers: readonly ModelFacts[]): void {
    const arrivedMs = Date.now();

    this.work = this.work.then(async () => {
      const previous = this.current();

      if (!previous) {
        return;
      }

      const tiles = { ...previous.tiles };
      const grams = { ...previous.grams };

      for (const facts of answers) {
        tiles[facts.model_id] = withAnswer(tiles[facts.model_id], facts, arrivedMs);

        if (facts.filament.state !== 'ready') {
          continue;
        }

        const total = facts.filament.value?.grams;

        if (total?.is_complete && total.known_g !== null && total.known_g !== undefined) {
          grams[facts.model_id] = total.known_g;
        } else {
          delete grams[facts.model_id];
        }
      }

      // Written also when the facts say the same: how new they are is kept with them.
      const library = { ...previous, tiles, grams };

      this.current.set(library);
      await this.storage.write(library);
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
      markDeviceCopy();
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
