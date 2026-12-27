/** What the menu of a revision does (M2.1): use it, rename it, delete it. */
import { DOCUMENT } from '@angular/common';
import { Injectable, inject } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { Surfaces, confirmDelete } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { ModelSaves } from '../data/model-saves';
import { ModelStore } from '../data/model-store';
import type { Revision } from '../data/model-types';
import { askQuestion } from '../states/question-dialog';
import { openRename } from './rename-dialog';

@Injectable()
export class RevisionActions {
  private readonly api = inject(ApiClient);

  private readonly saves = inject(ModelSaves);

  private readonly store = inject(ModelStore);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  private readonly document = inject(DOCUMENT);

  private readonly reload = () => this.store.reload();

  /** A revision that did not fit, or that only failed, asks first (M20). */
  async use(revision: Revision, origin: HTMLElement): Promise<void> {
    if (revision.status === 'poor_fit' || revision.status === 'print_failed') {
      const inUse = this.store.data()?.revisions.find((one) => one.is_in_use);
      const failing = revision.status === 'poor_fit' ? 'did not fit' : 'only failed to print';
      const chosen = await askQuestion(
        this.surfaces,
        {
          title: `Use revision ${revision.label}?`,
          text: `Revision ${revision.label} ${failing}.`,
          keep: inUse ? `Keep revision ${inUse.label}` : 'Cancel',
          confirm: `Use revision ${revision.label}`,
        },
        origin,
      );

      if (!chosen) {
        return;
      }
    }

    await this.saves.run(
      {
        doing: `using revision ${revision.label}`,
        notDone: `Revision ${revision.label} isn’t in use.`,
        about: origin,
        done: `Using revision ${revision.label}`,
        show: () => this.showInUse(revision.id),
        send: (idempotencyKey) =>
          this.api.put('/api/v1/library/revisions/{revision_id}/preferred', {
            path: { revision_id: revision.id },
            body: { preferred: true },
            idempotencyKey,
          }),
      },
      this.reload,
    );
  }

  private showInUse(revisionId: string): void {
    this.store.page.change((page) => ({
      ...page,
      in_use: revisionId,
      revisions: page.revisions.map((one) => ({ ...one, is_in_use: one.id === revisionId })),
    }));
  }

  rename(revision: Revision, origin: HTMLElement): void {
    openRename(this.surfaces, { store: this.store, revisionId: revision.id }, origin);
  }

  download(revision: Revision): void {
    const link = this.document.createElement('a');

    link.href = `/api/v1/library/files/${revision.view_file_id}/download`;
    link.download = '';
    link.click();
    this.toasts.success('Download started');
  }

  delete(revision: Revision, origin: HTMLElement): void {
    const next = revision.in_use_after_deleting;
    const comesIntoUse = next ? `Revision ${next} becomes the one in use. ` : '';

    void confirmDelete(this.surfaces, {
      title: `Delete revision ${revision.label}?`,
      names: [],
      consequence: `${comesIntoUse}You can’t undo this.`,
      keep: 'Keep it',
      delete: 'Delete revision',
      origin,
      run: (idempotencyKey) =>
        this.api.delete('/api/v1/catalogue/revisions/{revision_id}', {
          path: { revision_id: revision.id },
          idempotencyKey,
        }),
      deletedLater: () => this.reload(),
    }).closed.then((deleted) => {
      if (deleted) {
        this.reload();
        this.toasts.success(`Revision ${revision.label} deleted`);
      }
    });
  }
}
