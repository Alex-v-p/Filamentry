/**
 * The photo of an open form: uploaded when it is chosen, attached when the form is saved, and
 * deleted when it isn't. It belongs to the form and not to its field, which goes away while "Still
 * printing" is on.
 */
import { DestroyRef, Signal, computed, effect, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { ApiProblem } from '../../../core/api/problem';
import { randomId } from '../../../core/api/random-id';
import type { PhotoAnswer } from './answers';
import { photoProblem } from './photo-rules';

export interface PhotoOwner {
  /** The photo in the answers. */
  photo: Signal<PhotoAnswer | undefined>;

  put: (photo: PhotoAnswer | undefined) => void;

  /** False while a request with the present answers is under way. */
  canTake: () => boolean;

  /** Asked when the form goes away: whether a save, or the form opened again, still needs it. */
  isStillNeeded: () => boolean;
}

/** Call in an injection context, before anything that lets go of the save on closing. */
export function createPhotoUpload(owner: PhotoOwner) {
  const api = inject(ApiClient);
  const running = signal<Promise<boolean> | null>(null);
  const problem = signal<string | null>(null);

  /** Uploaded and not attached to a print yet. */
  const failed = signal<File | null>(null);
  let loosePhotoId: string | null = null;
  let generation = 0;
  let isClosed = false;

  // Also the photo of a form that was opened again. "Discard changes" empties the answers.
  effect(() => {
    const photo = owner.photo();

    if (photo?.kind === 'upload') {
      loosePhotoId = photo.uploadId;
    }
  });

  async function send(file: File, current: number): Promise<boolean> {
    const body = new FormData();

    body.append('photo', file);

    try {
      // No time limit: a large photo takes a while on a phone.
      const { id } = await firstValueFrom(
        api.post('/api/v1/printer/uploads/print-photos', { body, idempotencyKey: randomId() }),
      );

      if (isClosed || current !== generation || !owner.canTake()) {
        discard(id);
        return false;
      }

      loosePhotoId = id;
      owner.put({ kind: 'upload', uploadId: id, name: file.name, sizeBytes: file.size });

      return true;
    } catch (error) {
      if (current === generation) {
        failed.set(file);
        problem.set(ApiProblem.from(error).detail);
      }

      return false;
    }
  }

  /** A failure is silent: the server forgets a loose photo after a day anyway. */
  function discard(uploadId: string): void {
    api
      .delete('/api/v1/printer/uploads/print-photos/{photo_id}', {
        path: { photo_id: uploadId },
        idempotencyKey: randomId(),
      })
      .subscribe({ error: () => undefined });
  }

  inject(DestroyRef).onDestroy(() => {
    isClosed = true;

    if (loosePhotoId && !owner.isStillNeeded()) {
      discard(loosePhotoId);
    }
  });

  return {
    problem: problem.asReadonly(),

    isUploading: computed(() => running() !== null),

    /** Resolves to false when an upload that is under way fails. */
    finished: (): Promise<boolean> => running() ?? Promise.resolve(true),

    failed: failed.asReadonly(),

    add(file: File): void {
      if (running() || !owner.canTake()) {
        return;
      }
      failed.set(null);
      problem.set(photoProblem(file));

      if (problem() !== null) {
        return;
      }

      const upload = send(file, generation);

      running.set(upload);
      void upload.finally(() => {
        if (running() === upload) {
          running.set(null);
        }
      });
    },

    clearFailure(): void {
      problem.set(null);
      failed.set(null);
    },

    remove(): void {
      // Discarding an upload must also ignore any late reply, even after another pick.
      generation++;
      running.set(null);
      const photo = owner.photo();

      if (photo?.kind === 'upload') {
        discard(photo.uploadId);
        loosePhotoId = null;
      }

      owner.put(undefined);
    },
  };
}

export type PhotoUpload = ReturnType<typeof createPhotoUpload>;
