import { Injectable, inject, signal } from '@angular/core';

import type { ApiProblem } from '../../../core/api/problem';
import { isStale } from '../../../core/saves/save-rules';
import { Toasts } from '../../../shared/ui/toast';

/**
 * Tells every list of projects on screen to read again. An Undo in a toast can come after another
 * page was opened, so the change isn't told to the page that asked for it.
 */
@Injectable({ providedIn: 'root' })
export class ProjectChanges {
  private readonly toasts = inject(Toasts);

  private readonly count = signal(0);

  /** Raised by every change. */
  readonly latest = this.count.asReadonly();

  changed(): void {
    this.count.update((count) => count + 1);
  }

  /**
   * For `refused` of a save action. After a change on another device "Try again" would only send
   * the old version again, so the message without it takes the place of the one that is shown.
   */
  refused(problem: ApiProblem, notDone: string, subject: string): void {
    if (isStale(problem)) {
      this.toasts.error(`${notDone} ${problem.detail}`, { subject });
    }

    this.changed();
  }
}
