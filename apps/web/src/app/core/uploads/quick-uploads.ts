import { HttpClient, HttpEventType, HttpHeaders } from '@angular/common/http';
import {
  DOCUMENT,
  DestroyRef,
  Injectable,
  computed,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { catchError, filter, firstValueFrom, map, throwError } from 'rxjs';

import { ApiProblem } from '../api/problem';
import type { DropFinish, DropSummary, QuickResult, UploadReceipt } from '../api/quick-contracts';
import { SessionStore } from '../auth/session-store';
import { PendingSaves } from '../saves/pending-saves';
import { TabStorage } from '../saves/tab-storage';
import type { TrackedSave } from '../saves/tracked-save';
import { Viewport } from '../shell/viewport';
import {
  UploadQueue,
  type SendEvent,
  type Upload,
  type UploadItem,
} from '../../shared/adding/upload-queue';

export interface FileReceipt extends UploadReceipt {
  id: string;
}

export interface SavedDrop extends DropSummary, QuickResult {
  basis: string;
  files?: {
    item_id: string;
    name: string;
    entry_id?: string | null;
    stored: boolean;
    reason?: string | null;
  }[];
  finished: boolean;
  undone: boolean;
}

interface DropWrite {
  saving: TrackedSave<SavedDrop> | null;
  problem: string | null;
  result: SavedDrop | null;
}

const RECENT_DROPS = 'upload-drops';
const MOST_RECENT = 12;

function dropUrl(dropId: string): string {
  return `/api/v1/imports/drops/${encodeURIComponent(dropId)}`;
}

@Injectable({ providedIn: 'root' })
export class QuickUploads {
  private readonly http = inject(HttpClient);
  private readonly pending = inject(PendingSaves);
  private readonly viewport = inject(Viewport);
  private readonly storage = inject(TabStorage);
  private readonly session = inject(SessionStore);
  private readonly window = inject(DOCUMENT).defaultView;
  private readonly writes = signal<ReadonlyMap<string, DropWrite>>(new Map());
  private readonly recent = signal<readonly string[]>([]);
  private loaded = false;

  readonly queue = new UploadQueue<FileReceipt>((upload) => this.send(upload));

  readonly drops = computed(() => {
    const groups = new Map<string, UploadItem<FileReceipt>[]>();

    for (const item of this.queue.items()) {
      const group = groups.get(item.dropId);

      if (group) {
        group.push(item);
      } else {
        groups.set(item.dropId, [item]);
      }
    }

    const active = [...groups].reverse().map(([id, items]) => ({
      id,
      items,
      saved: items.filter((item) => item.result?.stored).length,
      refused: items.filter((item) => item.result && !item.result.stored).length,
      stopped: items.filter((item) => item.state === 'stopped').length,
      uploading: items.some((item) => ['waiting', 'uploading', 'retrying'].includes(item.state)),
      restored: false,
      write: this.writes().get(id),
    }));

    for (const id of this.recent()) {
      const write = this.writes().get(id);
      if (!groups.has(id) && write?.result) {
        active.push({
          id,
          items: [],
          saved: write.result.saved,
          refused: write.result.refused,
          stopped: 0,
          uploading: false,
          restored: true,
          write,
        });
      }
    }

    return active;
  });

  private readonly beforeUnload = (event: BeforeUnloadEvent) => {
    if (this.queue.isSending()) {
      event.preventDefault();
    }
  };

  constructor() {
    this.window?.addEventListener('beforeunload', this.beforeUnload);
    inject(DestroyRef).onDestroy(() => {
      this.window?.removeEventListener('beforeunload', this.beforeUnload);
      this.queue.clear();
    });

    effect(() => {
      const state = this.session.state();

      if (state === 'signed_out') {
        this.queue.clear();
        this.writes.set(new Map());
        this.recent.set([]);
        this.loaded = false;
      } else if (state === 'signed_in' && !this.loaded) {
        this.loaded = true;
        untracked(() => this.restore());
      }
    });

    effect(() => {
      for (const drop of this.drops()) {
        if (!drop.restored && !drop.write && drop.items.every((item) => item.result)) {
          untracked(() => this.finish(drop.id));
        }
      }
    });
  }

  add(files: readonly File[]): string | null {
    const id = this.queue.add(files, this.viewport.isPhone() ? 'phone' : 'computer');
    if (id) this.remember(id);
    return id;
  }

  finish(dropId: string, received = false): void {
    const drop = this.drops().find((one) => one.id === dropId);
    if (
      !drop ||
      drop.write?.saving ||
      drop.uploading ||
      (!received && drop.items.some((item) => !item.result))
    ) {
      return;
    }

    const ids = drop.restored
      ? drop.write?.result?.files?.map((file) => file.item_id)
      : drop.items.filter((item) => item.result).map((item) => item.itemId);
    if (!ids?.length) return;
    const body: DropFinish = { item_ids: ids, ...(received ? { finish_received: true } : {}) };
    this.write(dropId, 'finish', body, drop.write?.result ?? null);
  }

  undo(dropId: string, result: SavedDrop): void {
    this.write(dropId, 'undo', { basis: result.basis }, result);
  }

  checkAgain(save: TrackedSave<SavedDrop>): void {
    void this.pending.lookUp(save);
  }

  retry(item: UploadItem<FileReceipt>): void {
    if (this.writes().get(item.dropId)?.result?.finished) {
      this.add([item.file]);
      return;
    }
    this.queue.retry(item.id, item.state === 'stopped' && !item.problem?.isConnectionProblem);
  }

  private write(
    id: string,
    action: 'finish' | 'undo',
    body: DropFinish | { basis: string },
    previous: SavedDrop | null,
  ): void {
    if (this.writes().get(id)?.saving) {
      return;
    }

    const url = dropUrl(id);
    const save = this.pending.startQuick(
      body,
      (payload, key) =>
        this.http.post<SavedDrop>(`${url}/${action}`, payload, {
          headers: new HttpHeaders({ 'Idempotency-Key': key }),
        }),
      () => this.http.get<SavedDrop>(url),
    );

    this.setWrite(id, { saving: save, problem: null, result: previous });
    void this.follow(id, save, previous);
  }

  private async follow(
    id: string,
    save: TrackedSave<SavedDrop>,
    previous: SavedDrop | null,
  ): Promise<void> {
    const end = (await save.send()) ?? (await save.ended);
    if (this.writes().get(id)?.saving !== save) {
      return;
    }

    if (end.kind === 'done' && end.saved) {
      this.setWrite(id, { saving: null, result: end.saved, problem: null });
      this.remember(id);
      return;
    }

    const problem =
      end.kind === 'refused' || end.kind === 'closed'
        ? end.problem.detail
        : 'The drop couldn’t be read. Check your files.';

    this.setWrite(id, { saving: null, result: previous, problem });
  }

  private setWrite(id: string, write: DropWrite): void {
    this.writes.update((before) => new Map(before).set(id, write));
  }

  private remember(id: string): void {
    this.recent.update((previous) =>
      [id, ...previous.filter((one) => one !== id)].slice(0, MOST_RECENT),
    );
    this.storage.keep('filamentry.draft.', RECENT_DROPS, this.recent());
  }

  private restore(): void {
    const saved = this.storage.read('filamentry.draft.', RECENT_DROPS);

    if (!Array.isArray(saved)) {
      return;
    }

    const ids = saved
      .filter((id): id is string => typeof id === 'string' && /^[a-f0-9-]{36}$/i.test(id))
      .slice(0, MOST_RECENT);
    this.recent.set(ids);

    for (const id of ids) {
      void this.restoreDrop(id);
    }
  }

  private async restoreDrop(id: string): Promise<void> {
    try {
      const result = await firstValueFrom(this.http.get<SavedDrop>(dropUrl(id)));

      if (this.recent().includes(id) && !this.writes().has(id)) {
        this.setWrite(id, { saving: null, problem: null, result });
      }
    } catch {
      // Originals are still listed in All imports if the receipt cannot be reached.
    }
  }

  private send(upload: Upload) {
    const request = (proxyRefused = false) => {
      const form = new FormData();
      form.append('file', proxyRefused ? new Blob() : upload.file, upload.file.name);
      form.append('drop_id', upload.dropId);
      form.append('item_id', upload.itemId);
      form.append('expected_count', String(upload.expectedCount));
      if (upload.device) {
        form.append('device', upload.device);
      }

      if (upload.file.webkitRelativePath) {
        form.append('relative_path', upload.file.webkitRelativePath);
      }

      if (proxyRefused) {
        form.append('proxy_refused_bytes', String(upload.file.size));
      }

      return this.http.post<FileReceipt>('/api/v1/imports/uploads/files', form, {
        headers: new HttpHeaders({
          'Idempotency-Key': proxyRefused ? `${upload.key}:too-large` : upload.key,
        }),
        reportProgress: true,
        observe: 'events',
      });
    };

    return request().pipe(
      catchError((error: unknown) =>
        ApiProblem.from(error).status === 413 && upload.file.size > 0
          ? request(true)
          : throwError(() => error),
      ),
      map((event): SendEvent<FileReceipt> | null => {
        if (event.type === HttpEventType.UploadProgress) {
          return { kind: 'progress', loaded: event.loaded };
        }

        if (event.type === HttpEventType.Response && event.body) {
          return { kind: 'done', result: event.body };
        }

        return null;
      }),
      filter((event) => event !== null),
    );
  }
}
