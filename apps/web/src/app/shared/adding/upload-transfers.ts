import { Component, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

import { QuickUploads, type FileReceipt } from '../../core/uploads/quick-uploads';
import type { UploadItem } from './upload-queue';

const PAGE_SIZE = 50;

@Component({
  selector: 'app-upload-transfers',
  imports: [RouterLink],
  templateUrl: './upload-transfers.html',
})
export class UploadTransfers {
  protected readonly uploads = inject(QuickUploads);
  protected readonly shown = signal<ReadonlyMap<string, number>>(new Map());

  protected show(id: string): void {
    this.shown.update((current) => new Map(current).set(id, (current.get(id) ?? 0) + PAGE_SIZE));
  }

  protected refusedFiles(
    items: readonly UploadItem<FileReceipt>[],
  ): readonly UploadItem<FileReceipt>[] {
    return items.filter((item) => item.result && !item.result.stored).slice(0, 3);
  }

  protected retryFailed(items: readonly UploadItem<FileReceipt>[]): void {
    for (const item of items) {
      if (item.state === 'stopped') {
        this.uploads.retry(item);
      }
    }
  }

  protected hide(id: string): void {
    this.shown.update((current) => {
      const updated = new Map(current);
      updated.delete(id);
      return updated;
    });
  }
}
