import { Component, inject } from '@angular/core';

import { Toasts } from '../../shared/ui/toast';

/** P8.1 to P8.6: the toasts themselves appear at the bottom of the window. */
@Component({
  selector: 'app-surfaces-patterns-toasts',
  template: `
    <div class="row g8 wrap">
      <button type="button" class="btn" (click)="toasts.success('Link copied')">
        1. It worked
      </button>

      <button type="button" class="btn" #undo (click)="archive(undo)">2, 3. Undo</button>

      <button type="button" class="btn" #failed (click)="fail(failed)">4. It didn’t work</button>

      <button type="button" class="btn" #notUndone (click)="failUndo(notUndone)">
        5. Undo didn’t work
      </button>

      <button type="button" class="btn" #used (click)="useUp(used)">6. One at a time</button>
    </div>
  `,
})
export class SurfacesPatternsToasts {
  protected readonly toasts = inject(Toasts);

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
    this.toasts.error('Fan guard isn’t archived. Filamentry didn’t answer.', {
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

  protected useUp(about: HTMLElement): void {
    this.toasts.success('Black A marked as used up', {
      action: { label: 'Undo', run: () => undefined },
      about,
    });
  }
}
