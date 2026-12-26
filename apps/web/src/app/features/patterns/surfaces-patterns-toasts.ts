import { Component, inject } from '@angular/core';

import { ApiProblem } from '../../core/api/problem';
import { PendingSaves } from '../../core/saves/pending-saves';
import { GoneItems, ItemRef, Toasts } from '../../shared/ui/toast';

const DELETED = new ApiProblem({
  kind: 'problem',
  status: 404,
  code: 'not_found',
  detail: 'This model does not exist.',
});

/** P8.1 to P8.6, P8.13 and P8.14: the toasts themselves appear at the bottom of the window. */
@Component({
  selector: 'app-surfaces-patterns-toasts',
  template: `
    <div class="row g8 wrap">
      <button type="button" class="btn" (click)="toasts.success('Link copied')">
        1. It worked
      </button>

      <button type="button" class="btn" #undo (click)="archive(undo)">2, 3. Undo</button>

      <button type="button" class="btn" #failed (click)="fail(failed)">
        4. The server said no
      </button>

      <button type="button" class="btn" #notUndone (click)="failUndo(notUndone)">
        5. Undo was refused
      </button>

      <button type="button" class="btn" #used (click)="useUp(used)">6. One at a time</button>

      <button type="button" class="btn" #silent (click)="getNoAnswer(silent)">13. No answer</button>

      <button type="button" class="btn" (click)="showUnsaved()">14. Not saved</button>

      <button type="button" class="btn" (click)="showDeleted()">15. Deleted elsewhere</button>
    </div>
  `,
})
export class SurfacesPatternsToasts {
  protected readonly toasts = inject(Toasts);

  private readonly pending = inject(PendingSaves);

  private readonly goneItems = inject(GoneItems);

  protected archive(about: HTMLElement): void {
    this.toasts.success('Fan guard archived', {
      action: {
        label: 'Undo',
        run: () => this.toasts.success('Fan guard is back in the library'),
      },
      about,
    });
  }

  protected fail(about: HTMLElement): void {
    this.toasts.error('Fan guard isn’t archived. The server’s disk is full.', {
      action: { label: 'Try again', run: () => this.archive(about) },
      about,
    });
  }

  protected failUndo(about: HTMLElement): void {
    this.toasts.error('Couldn’t undo this.', {
      action: { label: 'Open Activity', run: () => undefined },
      about,
    });
  }

  protected getNoAnswer(about: HTMLElement): void {
    this.toasts.noAnswer('No answer about archiving Fan guard. It may have worked.', {
      action: {
        label: 'Check again',
        staysOpen: true,
        run: () => new Promise((resolve) => setTimeout(resolve, 1_000)),
      },
      about,
    });
  }

  /** Comes back after every other toast, until it is closed. */
  protected showUnsaved(): void {
    this.toasts.setUnsaved({
      text: 'Black E isn’t saved.',
      action: { label: 'Open again', run: () => this.toasts.setUnsaved(null) },
      askToClose: () => this.toasts.setUnsaved(null),
    });
  }

  /** "Open again" for a model that the server says is deleted, with made-up text. */
  protected showDeleted(): void {
    const item: ItemRef = { noun: 'model', id: 'pattern' };

    this.pending.keep({
      id: 'edit-model-pattern',
      name: 'Cable comb',
      title: 'Cable comb',
      about: 'Description of Cable comb',
      item,
      changes: [
        { label: 'Description', text: 'Holds five cables.\nPrint flat, no supports.' },
        { label: 'Picture', text: 'cable-comb-on-desk.jpg' },
      ],
      reopen: () => void this.goneItems.report(item, DELETED),
      contents: null,
      save: null,
      problem: DELETED,
      saved: () => undefined,
      released: () => undefined,
    });
    this.goneItems.report(item, DELETED);
  }

  protected useUp(about: HTMLElement): void {
    this.toasts.success('Black A marked as used up', {
      action: { label: 'Undo', run: () => undefined },
      about,
    });
  }
}
