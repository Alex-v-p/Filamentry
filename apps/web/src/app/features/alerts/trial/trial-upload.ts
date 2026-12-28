import { DestroyRef, Injectable, inject, signal } from '@angular/core';
import { of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { randomId } from '../../../core/api/random-id';
import { SessionCache } from '../../../core/data/session-cache';
import { PendingSaves } from '../../../core/saves/pending-saves';
import { UnsavedChanges } from '../../../shared/ui/surface';
import { TrialData } from './trial-data';
import { pictures } from './trial-words';

type SkipReason = components['schemas']['SkipReason'];
type UploadedPicture = components['schemas']['UploadedPicture'];

const SKIP_WORDS: Record<SkipReason, readonly [one: string, many: string]> = {
  demo_picture: [
    'is a demo picture, not from your printer',
    'are demo pictures, not from your printer',
  ],
  not_a_picture: ['isn’t a JPG or PNG picture', 'aren’t JPG or PNG pictures'],
  too_large: ['is larger than 10 MB', 'are larger than 10 MB'],
  too_many: ['would go over 5,000 pictures', 'would go over 5,000 pictures'],
  same_second: ['has the same time as another picture', 'have the same time as another picture'],
  no_longer_kept: ['is no longer kept', 'are no longer kept'],
};

interface UploadBatch {
  trialId: string;
  uploadId: string;
  files: readonly File[];
  next: number;
}

export interface SkippedFiles {
  reason: SkipReason;
  names: string[];
}

export function skippedWords(group: SkippedFiles): string {
  const count = group.names.length;
  const why = SKIP_WORDS[group.reason][count === 1 ? 0 : 1];
  const preview = group.names.slice(0, 2).join(', ');
  const rest = count > 2 ? ` and ${count - 2} more` : '';

  return `${count} ${why} (${preview}${rest})`;
}

export function savedImportWords(result: components['schemas']['AddedPictures']): string {
  const skipped = result.skipped.reduce((total, group) => total + group.count, 0);
  const summary = `${pictures(result.added)} added, ${result.already_there} already there, ${skipped} skipped.`;
  const reasons = result.skipped.map(
    ({ count, reason }) => `${count} ${SKIP_WORDS[reason][count === 1 ? 0 : 1]}`,
  );

  return reasons.length ? `${summary} ${reasons.join('. ')}.` : summary;
}

@Injectable()
export class TrialUpload {
  private readonly api = inject(ApiClient);

  private readonly pending = inject(PendingSaves);

  private readonly data = inject(TrialData);

  private destroyed = false;

  private batch: object | null = null;

  readonly progress = signal<{ done: number; total: number } | null>(null);

  readonly sending = signal(false);

  readonly remaining = signal<UploadBatch | null>(null);

  readonly skipped = signal<SkippedFiles[]>([]);

  readonly alreadyThere = signal(0);

  readonly problem = signal<string | null>(null);

  readonly waiting = signal<(() => Promise<void>) | null>(null);

  constructor() {
    const unregister = inject(UnsavedChanges).register({
      sentence: () =>
        this.progress()
          ? 'Pictures are still being added. Pictures already added will stay.'
          : null,
      lastField: () => null,
      discard: () => this.stop(),
    });

    const clear = inject(SessionCache).register(() => {
      this.stop();
      this.remaining.set(null);
      this.skipped.set([]);
    });

    inject(DestroyRef).onDestroy(() => {
      this.destroyed = true;
      clear();
      unregister();
      this.stop();
      this.remaining.set(null);
    });
  }

  stop(): void {
    this.batch = null;
    this.progress.set(null);
  }

  add(trialId: string, files: readonly File[]): Promise<void> {
    return this.send({ trialId, files, uploadId: randomId(), next: 0 }, false);
  }

  resume(): void {
    const batch = this.remaining();

    if (batch) {
      void this.send(batch, true);
    }
  }

  private async send(
    { trialId, files, uploadId, next }: UploadBatch,
    continuing: boolean,
  ): Promise<void> {
    if (this.destroyed || !files.length || this.progress() || this.sending() || this.waiting()) {
      return;
    }

    const batch = {};

    this.batch = batch;
    this.problem.set(null);

    if (!continuing) {
      this.skipped.set([]);
      this.alreadyThere.set(0);
    }

    const total = files.length - next;

    this.progress.set({ done: 0, total });

    for (let index = next; index < files.length; index += 1) {
      if (this.batch !== batch) {
        break;
      }

      const file = files[index];
      const rest = (from: number) => {
        this.remaining.set(from < files.length ? { trialId, uploadId, files, next: from } : null);
      };

      rest(index);

      const body = new FormData();

      body.append('file', file);
      body.append('upload_id', uploadId);

      const save = this.pending.start<UploadedPicture | null>({
        send: (idempotencyKey) =>
          this.api.post('/api/v1/ai/uploads/trials/{trial_id}/pictures', {
            path: { trial_id: trialId },
            body,
            idempotencyKey,
          }),
        readSaved: (stored) => {
          const outcome = stored?.['outcome'];
          const reason = stored?.['reason'];
          const id = stored?.['picture_id'];

          if (outcome !== 'added' && outcome !== 'already_there' && outcome !== 'skipped') {
            return of(null);
          }

          return of({
            outcome,
            reason:
              typeof reason === 'string' && Object.hasOwn(SKIP_WORDS, reason)
                ? (reason as SkipReason)
                : null,
            picture_id: typeof id === 'string' ? id : null,
          });
        },
      });
      this.sending.set(true);

      const end = await save.send();

      this.sending.set(false);

      if (!end) {
        this.waiting.set(() => this.pending.lookUp(save));
        this.problem.set('No answer. It may have worked.');
        void save.ended.then((later) => {
          this.waiting.set(null);
          this.problem.set(
            later.kind === 'refused' || later.kind === 'closed'
              ? `Couldn’t add all the pictures. ${later.problem.detail}`
              : null,
          );

          if (later.kind === 'done' && !this.destroyed) {
            rest(index + 1);
            this.record(later.saved, file.name);
          }

          this.data.changed();
        });
        break;
      }

      if (this.destroyed) {
        break;
      }

      if (end.kind === 'refused' || end.kind === 'closed') {
        this.problem.set(`Couldn’t add all the pictures. ${end.problem.detail}`);
        break;
      }

      rest(index + 1);
      this.record(end.kind === 'done' ? end.saved : null, file.name);

      if (this.batch === batch) {
        this.progress.set({ done: index - next + 1, total });
      }
    }

    this.data.changed();

    if (this.batch === batch) {
      this.stop();
    }
  }

  private record(result: UploadedPicture | null, fileName: string): void {
    if (result?.outcome === 'already_there') {
      this.alreadyThere.update((count) => count + 1);
    }

    const reason = result?.reason;

    if (!reason) {
      return;
    }

    this.skipped.update((groups) => {
      const group = groups.find((one) => one.reason === reason);

      return group
        ? groups.map((one) => (one === group ? { reason, names: [...one.names, fileName] } : one))
        : [...groups, { reason, names: [fileName] }];
    });
  }
}
