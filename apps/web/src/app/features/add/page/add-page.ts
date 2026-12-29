/** Add a model (B1) and the files on their way (B21, B24, B25). */
import {
  Component,
  DestroyRef,
  ElementRef,
  computed,
  effect,
  inject,
  input,
  signal,
  viewChild,
} from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { firstValueFrom } from 'rxjs';

import { RequestKey } from '../../../core/api/idempotency';
import { ApiProblem } from '../../../core/api/problem';
import { createResource } from '../../../core/data/resource';
import { Connection } from '../../../core/shell/connection';
import { Viewport } from '../../../core/shell/viewport';
import { QuickUploads } from '../../../core/uploads/quick-uploads';
import { AddFilesButton } from '../../../shared/adding/add-files-button';
import { UploadTransfers } from '../../../shared/adding/upload-transfers';
import { formatFileSize } from '../../../shared/adding/file-size';
import { UploadList, UploadRow } from '../../../shared/adding/upload-list';
import { UploadItem, UploadQueue } from '../../../shared/adding/upload-queue';
import { LoadContent, LoadEmpty, LoadSkeleton, LoadState, Note } from '../../../shared/ui/feedback';
import { Icon } from '../../../shared/ui/icon/icon';
import { Surfaces } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { importLinks } from '../data/import-links';
import type { ImportDetail, ImportDraft, ImportList, ImportRow } from '../data/import-types';
import { ImportsApi } from '../data/imports-api';
import { reasonFor } from '../text/reason-words';
import { isBeingRead, rowAction, statusWords } from '../text/status-words';
import { LeaveUploadDialog } from './leave-upload-dialog';
import { RecentImports } from './recent-imports';

const WHILE_READING_MS = 2_000;

const OTHERWISE_MS = 30_000;

const POLL_FILES = 100;

/** A single file that takes longer than this to read opens its own page (B27). */
const OPENS_WHILE_READING_MS = 3_000;

/** The server reports no sign of life of the part that checks files for this long (B18.7). */
const CHECKER_SILENT_MS = 60_000;

const FOLDER_REFUSED =
  'A folder can’t be dropped here yet. Open the folder and drop the files that are in it.';

@Component({
  selector: 'app-add-page',
  imports: [
    AddFilesButton,
    Icon,
    LoadContent,
    LoadEmpty,
    LoadSkeleton,
    LoadState,
    Note,
    RecentImports,
    RouterLink,
    UploadList,
    UploadTransfers,
  ],
  templateUrl: './add-page.html',
  host: {
    class: 'block',
    '(document:dragover)': 'onDragOver($event)',
    '(document:drop)': 'onDrop($event)',
    '(window:beforeunload)': 'onBeforeUnload($event)',
  },
})
export class AddPage {
  private readonly api = inject(ImportsApi);

  private readonly uploads = inject(QuickUploads);

  private readonly router = inject(Router);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  protected readonly connection = inject(Connection);

  private readonly viewport = inject(Viewport);

  protected readonly links = importLinks;

  /** From the address, when the planner asks for the sliced file of one plate. */
  readonly plate = input<string>();

  readonly model = input<string>();

  protected readonly isForPlate = computed(() => !!this.plate() && !!this.model());

  protected readonly reviewFirst = signal(false);

  protected readonly detailed = computed(() => this.isForPlate() || this.reviewFirst());

  private readonly chooser = viewChild.required<ElementRef<HTMLInputElement>>('chooser');

  readonly queue = new UploadQueue<ImportRow>((upload) =>
    this.api.upload(upload, this.viewport.isPhone() ? 'phone' : 'computer'),
  );

  protected readonly recent = createResource<string, ImportList>({
    params: () => 'recent',
    load: () => this.api.list({ limit: 20 }),
    isEmpty: (list) => list.items.length === 0,
  });

  protected readonly rows = computed(() => this.rowsOf(this.queue.items()));

  protected readonly title = computed(() => {
    const count = this.queue.items().length;

    return `Adding ${count} ${count === 1 ? 'file' : 'files'}`;
  });

  protected readonly checkerIsSilent = computed(() => {
    const list = this.recent.data();

    if (!list || list.waiting === 0) {
      return false;
    }

    const seen = list.checker_seen_at;

    return seen === null || Date.now() - Date.parse(seen) > CHECKER_SILENT_MS;
  });

  protected readonly refusedDrop = signal('');

  private hasOpened = false;

  /** Uploads that turned out to go with another file, by the id of the upload row. */
  private readonly joined = signal<ReadonlyMap<number, { id: string; name: string }>>(new Map());

  constructor() {
    inject(DestroyRef).onDestroy(() => this.queue.destroy());
    this.keepFresh();
    this.openTheOnlyFile();
  }

  /** The guard of the route: leaving stops an upload that is under way. */
  async mayLeave(): Promise<boolean> {
    if (!this.queue.isSending()) {
      return true;
    }

    const dialog = this.surfaces.open<LeaveUploadDialog, string, boolean>(LeaveUploadDialog, {
      kind: 'dialog',
      title: 'Leave while a file is uploading?',
      data: this.leaveSentence(),
      ignoreOutsideClick: true,
    });

    return (await dialog.closed) === true;
  }

  protected choose(): void {
    if (!this.connection.isOffline()) {
      this.chooser().nativeElement.click();
    }
  }

  protected onChosen(): void {
    const input = this.chooser().nativeElement;

    this.take(Array.from(input.files ?? []));
    // Choosing the same file again must say so too.
    input.value = '';
  }

  protected onDragOver(event: DragEvent): void {
    if (event.dataTransfer?.types.includes('Files')) {
      // Without this the browser opens the file and leaves the app.
      event.preventDefault();
    }
  }

  protected onDrop(event: DragEvent): void {
    const data = event.dataTransfer;

    if (!data?.types.includes('Files')) {
      return;
    }

    event.preventDefault();

    if (this.connection.isOffline()) {
      this.toasts.error('Nothing was added. Adding files needs a connection.');
      return;
    }

    const isFolder = Array.from(data.items ?? []).map(
      (item) => item.webkitGetAsEntry?.()?.isDirectory === true,
    );
    const files = Array.from(data.files).filter((_, index) => !isFolder[index]);

    this.refusedDrop.set(isFolder.includes(true) ? FOLDER_REFUSED : '');
    if (this.detailed()) {
      this.take(files);
    } else {
      this.uploads.queue.add(files);
    }
  }

  protected onBeforeUnload(event: BeforeUnloadEvent): void {
    if (this.queue.isSending()) {
      event.preventDefault();
    }
  }

  protected act(id: number): void {
    const item = this.queue.items().find((one) => one.id === id);

    if (!item) {
      return;
    }

    if (item.state === 'done' && item.result) {
      const importId = this.joined().get(id)?.id ?? item.result.id;

      void this.router.navigateByUrl(this.links.review(importId));
    } else {
      this.queue.retry(id);
    }
  }

  /** Cancel: what is still being read leaves the list of imports too. A read one only leaves here. */
  protected remove(id: number): void {
    const item = this.queue.items().find((one) => one.id === id);

    if (!item) {
      return;
    }

    this.queue.remove(id);

    if (item.result && isBeingRead(item.result.status)) {
      void this.cancelIfStillRead(item.result);
    }
  }

  protected cancelAll(): void {
    for (const item of this.queue.items()) {
      if (item.state !== 'done') {
        this.queue.remove(item.id);
      }
    }
  }

  protected async cancelRead(row: ImportRow): Promise<void> {
    try {
      await firstValueFrom(this.api.discard([row.id], new RequestKey().keyFor(row.id)));
    } catch (error) {
      this.toasts.error(`${row.file_name} isn’t cancelled. ${ApiProblem.from(error).detail}`);
      return;
    }

    this.recent.reload();
    this.toasts.success(`${row.file_name} was cancelled`, {
      action: {
        label: 'Undo',
        run: async () => {
          try {
            await firstValueFrom(this.api.putBack([row.id], new RequestKey().keyFor(row.id)));
            this.recent.reload();
          } catch (error) {
            this.toasts.error(`${row.file_name} isn’t back. ${ApiProblem.from(error).detail}`);
          }
        },
      },
    });
  }

  /**
   * What the row shows may be old. A file that joined another one meanwhile must stay: discarding
   * it would take it off that import.
   */
  private async cancelIfStillRead(row: ImportRow): Promise<void> {
    let detail: ImportDetail;

    try {
      detail = await firstValueFrom(this.api.detail(row.id));
    } catch (error) {
      this.toasts.error(`${row.file_name} isn’t cancelled. ${ApiProblem.from(error).detail}`);
      return;
    }

    if (detail.id === row.id && isBeingRead(detail.status)) {
      await this.cancelRead(row);
    }
  }

  private take(files: File[]): void {
    this.hasOpened = false;
    this.queue.add(files);
  }

  private rowsOf(items: readonly UploadItem<ImportRow>[]): UploadRow[] {
    const seen = new Set<string>();

    return items.map((item) => {
      const isRepeat = !!item.result && seen.has(item.result.id);

      if (item.result) {
        seen.add(item.result.id);
      }

      const row: UploadRow = {
        id: item.id,
        name: item.file.name,
        size: item.file.size,
        state: item.state,
        loaded: item.loaded,
        line: '',
        word: '',
        isBad: false,
        action: null,
      };

      return { ...row, ...this.saidAbout(item, isRepeat) };
    });
  }

  private saidAbout(item: UploadItem<ImportRow>, isRepeat: boolean): Partial<UploadRow> {
    if (item.state === 'waiting') {
      return { line: 'Starts when the files before it are done.', word: 'Waiting' };
    }

    if (item.state === 'uploading') {
      return { line: `Uploading ${formatFileSize(item.file.size)}` };
    }

    if (item.state === 'retrying') {
      return {
        line: `Connection lost. Starts again in ${item.retryInSeconds} s, from the start of the file.`,
        word: 'Stopped',
        isBad: true,
        action: 'Try now',
      };
    }

    if (item.state === 'stopped' || !item.result) {
      return {
        line: `Not added. ${item.problem?.detail ?? 'Try again.'}`,
        word: 'Stopped',
        isBad: true,
        action: 'Try again',
      };
    }

    const result = item.result;
    const word = statusWords(result.status).word;
    const main = this.joined().get(item.id);

    if (main) {
      return {
        line: `Goes with ${main.name}. Nothing is in your library until you add it.`,
        word,
        action: 'Open',
      };
    }

    if (isRepeat) {
      return { line: 'The same file as another one here. One of them is used.', word };
    }

    if (result.status === 'turned_down') {
      const reason = reasonFor(result.reason_code, result);

      return { line: `${reason.short}. ${reason.text}`, word, isBad: true };
    }

    if (isBeingRead(result.status)) {
      return { line: 'Uploaded. Reading the file.', word };
    }

    const line =
      result.status === 'not_read'
        ? reasonFor(result.reason_code, result).text
        : 'Nothing is in your library until you add it.';

    return { line, word, action: rowAction(result) };
  }

  private leaveSentence(): string {
    const items = this.queue.items();
    const arrived = items.filter((item) => item.state === 'done').map((item) => item.file.name);
    const lost = items.filter((item) => item.state !== 'done').map((item) => item.file.name);
    const kept =
      arrived.length > 0
        ? ` Already uploaded, and waiting in Recent imports: ${arrived.join(', ')}.`
        : '';

    return `These stop and aren’t added: ${lost.join(', ')}.${kept}`;
  }

  /** While something is being read the answers are fetched again, else now and then. */
  private keepFresh(): void {
    const isReading = computed(
      () =>
        this.queue.items().some((item) => item.result && isBeingRead(item.result.status)) ||
        (this.recent.data()?.items ?? []).some((row) => isBeingRead(row.status)),
    );

    effect((onCleanup) => {
      const timer = setInterval(
        () => {
          this.recent.reload();
          void this.followUploads();
        },
        isReading() ? WHILE_READING_MS : OTHERWISE_MS,
      );

      onCleanup(() => clearInterval(timer));
    });
  }

  private async followUploads(): Promise<void> {
    const unread = this.queue
      .items()
      .filter((item) => item.result && isBeingRead(item.result.status));

    if (unread.length === 0) {
      return;
    }

    try {
      for (let offset = 0; offset < unread.length; offset += POLL_FILES) {
        const batch = unread.slice(offset, offset + POLL_FILES);
        const list = await firstValueFrom(
          this.api.list({ ids: batch.map((item) => item.result!.id), limit: POLL_FILES }),
        );

        for (const item of batch) {
          const newer = list.items.find((row) => row.id === item.result!.id);

          if (newer) {
            this.queue.setResult(item.id, newer);
          } else {
            await this.followMissing(item.id, item.result!);
          }
        }
      }
    } catch {
      // Asked again in a moment; the list of recent imports says when the server is away.
    }
  }

  /** The list leaves out a file that goes with another one; its page leads to that one. */
  private async followMissing(itemId: number, row: ImportRow): Promise<void> {
    const detail = await firstValueFrom(this.api.detail(row.id));

    if (detail.id === row.id) {
      this.queue.setResult(itemId, detail);
      return;
    }

    const own = detail.goes_with.find((file) => file.id === row.id);

    if (!own) {
      return;
    }

    this.joined.update((all) =>
      new Map(all).set(itemId, { id: detail.id, name: detail.file_name }),
    );
    this.queue.setResult(itemId, { ...row, status: own.status });
  }

  /**
   * Answers "which plate" of the review with the plate the owner came from. Everything is still
   * shown there, and nothing joins the library before that.
   */
  private async putWithPlate(row: ImportRow): Promise<void> {
    // A file with several plates finds them by itself, and one that was added has its place.
    if (row.status === 'added' || row.found?.plates !== 1) {
      this.toasts.error('Choose on this page which plate the file is for.');
      return;
    }

    const place = {
      kind: 'plate' as const,
      model_id: this.model()!,
      plate_id: this.plate()!,
      contents: [],
    };
    const body = {
      version: row.version,
      changes: { belongs_to: place } as unknown as ImportDraft,
      clear: [],
    };

    try {
      await firstValueFrom(this.api.changeDraft(row.id, body, new RequestKey().keyFor(body)));
    } catch {
      this.toasts.error('Choose on this page which plate the file is for.');
    }
  }

  /** One dropped file goes to its own page; a turned-down one stays here with its reason. */
  private openTheOnlyFile(): void {
    effect((onCleanup) => {
      const items = this.queue.items();
      const [only] = items;

      if (items.length !== 1 || !only.result || only.result.status === 'turned_down') {
        return;
      }

      if (this.hasOpened) {
        return;
      }

      const result = only.result;
      const target = this.links.review(result.id);
      const open = () => {
        this.hasOpened = true;
        void this.router.navigateByUrl(target);
      };

      if (!isBeingRead(result.status)) {
        if (this.isForPlate()) {
          this.hasOpened = true;
          void this.putWithPlate(result).then(open);
        } else {
          open();
        }

        return;
      }

      // Which plate it is for can only be said of a file that is read.
      if (this.isForPlate()) {
        return;
      }

      const timer = setTimeout(open, OPENS_WHILE_READING_MS);

      onCleanup(() => clearTimeout(timer));
    });
  }
}
