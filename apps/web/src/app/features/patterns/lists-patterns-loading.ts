/** Board P9: loading, skeletons, progress, background jobs. */
import { Component, signal } from '@angular/core';
import { NEVER, Observable, of, timer, map, throwError } from 'rxjs';

import { createResource } from '../../core/data/resource';
import { Button } from '../../shared/ui/button/button';
import { LoadContent, LoadSkeleton } from '../../shared/ui/feedback/load-slots';
import { LoadState } from '../../shared/ui/feedback/load-state';
import { Note } from '../../shared/ui/feedback/note';
import { ProgressBar } from '../../shared/ui/feedback/progress-bar';
import { ShowNew } from '../../shared/ui/feedback/show-new';
import { SkeletonRows, SkeletonTile } from '../../shared/ui/feedback/skeletons';
import { Working } from '../../shared/ui/feedback/working';
import { PatternCell } from './lists-patterns-cell';

/** How long the live example waits for its answer; `never` shows the 10 s and 30 s steps. */
type Delay = 'quick' | 'slow' | 'never';

const DELAY_MS: Record<Exclude<Delay, 'never'>, number> = { quick: 100, slow: 500 };

@Component({
  selector: 'app-lists-patterns-loading',
  imports: [
    Button,
    LoadContent,
    LoadSkeleton,
    LoadState,
    Note,
    PatternCell,
    ProgressBar,
    ShowNew,
    SkeletonRows,
    SkeletonTile,
    Working,
  ],
  templateUrl: './lists-patterns-loading.html',
  host: { class: 'col g32' },
})
export class ListsPatternsLoading {
  protected readonly startedAtMs = Date.now() - 6000;

  private readonly request = signal<{ delay: Delay; attempt: number } | undefined>(undefined);

  protected readonly example = createResource<{ delay: Delay; attempt: number }, string>({
    params: this.request,
    load: ({ delay }): Observable<string> => {
      if (delay === 'never') {
        return NEVER;
      }

      return delay === 'quick'
        ? of('13 models')
        : timer(DELAY_MS.slow).pipe(map(() => '13 models'));
    },
  });

  private hasAnswered = false;

  /** Answers once; every load after that fails, as a refresh without a server does. */
  protected readonly stale = createResource<string, string>({
    params: () => 'library',
    load: () => {
      if (this.hasAnswered) {
        return throwError(() => new Error('No connection'));
      }

      this.hasAnswered = true;

      return of('13 models');
    },
  });

  protected start(delay: Delay): void {
    this.request.update((previous) => ({ delay, attempt: (previous?.attempt ?? 0) + 1 }));
  }
}
