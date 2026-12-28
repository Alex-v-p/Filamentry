import { Component, computed, effect, inject, untracked } from '@angular/core';
import { Router } from '@angular/router';

import { aiLinks } from '../../../core/ai/ai-links';
import { pendingRun } from '../../../core/ai/run-follow';
import { ApiClient } from '../../../core/api/api-client';
import { keepFresh } from '../../../core/data/freshness';
import { createResource } from '../../../core/data/resource';
import { formatDuration } from '../../../core/format/duration';
import { formatDateTime } from '../../../core/format/instant';
import { withAnswerLimit } from '../../../core/saves/answer-limit';
import { Button } from '../../../shared/ui/button/button';
import { LoadContent, LoadSkeleton, LoadState, SkeletonRows } from '../../../shared/ui/feedback';
import { SampleMark } from '../../../shared/ui/numbers/sample-mark';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { AiSettingsActions } from './ai-settings-actions';
import { AiRunAction } from './run-action';
import {
  RunRow,
  TASK,
  outcomeWords,
  runProgress,
  runStatus,
  stopReason,
  usedThings,
} from './run-words';
import { resultLink, settingsLinks } from './settings-links';

type RunDetailsData = { id: string; camera?: never } | { id?: never; camera: RunRow };

@Component({
  selector: 'app-ai-run-details',
  imports: [
    AiRunAction,
    Button,
    LoadContent,
    LoadSkeleton,
    LoadState,
    SampleMark,
    SkeletonRows,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
  ],
  templateUrl: './run-details.html',
})
export class AiRunDetails {
  private readonly api = inject(ApiClient);
  private readonly router = inject(Router);
  private readonly surfaces = inject(Surfaces);
  private readonly surface = injectSurface<RunDetailsData>();
  private readonly actions = inject(AiSettingsActions);

  protected readonly camera = this.surface.data.camera;
  protected readonly task = TASK;
  protected readonly dateTime = formatDateTime;
  protected readonly duration = formatDuration;
  protected readonly status = runStatus;
  protected readonly progress = runProgress;
  protected readonly used = usedThings;
  protected readonly outcome = outcomeWords;
  protected readonly stopReason = stopReason;

  protected readonly details = createResource({
    params: () => this.surface.data.id,
    load: (run_id) =>
      withAnswerLimit(this.api.get('/api/v1/ai/runs/{run_id}/details', { path: { run_id } })),
  });

  protected readonly actionRun = computed(() => {
    const run = this.details.data();

    return run && run.button !== 'details' ? run : null;
  });

  protected readonly result = computed(() => {
    const run = this.details.data();

    if (!run?.id || run.status !== 'succeeded') {
      return null;
    }

    // The existing question panel also opens its library filters when it reads the result.
    if (run.result === 'answer' || run.result === 'change' || run.result === 'filters') {
      return run.id;
    }

    return resultLink(run);
  });

  constructor() {
    keepFresh(
      {
        busy: this.details.busy,
        reload: () => {
          const run = this.details.data();

          if (run && pendingRun(run)) {
            this.details.reload();
          }
        },
      },
      { everyMs: 5_000 },
    );

    let seenRevision = this.actions.revision();

    effect(() => {
      const revision = this.actions.revision();

      if (revision !== seenRevision) {
        seenRevision = revision;
        untracked(() => this.details.reload());
      }
    });
  }

  protected started(run: RunRow): string {
    return formatDateTime(run.started_at) ?? (run.status === 'queued' ? 'Not started' : 'Unknown');
  }

  protected showResult(): void {
    const run = this.details.data();
    const result = this.result();

    if (!result || !run) {
      return;
    }

    this.surface.close();

    void this.surface.closed.then(() => {
      const isQuestion =
        run.result === 'answer' || run.result === 'change' || run.result === 'filters';

      return this.router.navigateByUrl(isQuestion ? aiLinks.answer(this.router, result) : result);
    });
  }

  protected showActivity(): void {
    const id = this.surface.data.id;

    if (id) {
      this.goTo(settingsLinks.runActivity(id));
    }
  }

  protected showPrint(id: string): void {
    this.goTo(settingsLinks.print(id));
  }

  private goTo(address: string): void {
    this.surface.close();
    void this.surface.closed.then(() => this.router.navigateByUrl(address));
  }

  protected showFirstTry(id: string): void {
    this.surface.close();
    void this.surface.closed.then(() =>
      openRunDetails(this.surfaces, id, this.surface.origin ?? undefined),
    );
  }
}

export function openRunDetails(surfaces: Surfaces, id: string, origin?: HTMLElement): void {
  surfaces.open<AiRunDetails, RunDetailsData>(AiRunDetails, {
    kind: 'drawer',
    title: 'Run details',
    data: { id },
    address: { run: id },
    origin,
  });
}

export function openCameraRun(surfaces: Surfaces, camera: RunRow, origin?: HTMLElement): void {
  surfaces.open<AiRunDetails, RunDetailsData>(AiRunDetails, {
    kind: 'drawer',
    title: 'Run details',
    data: { camera },
    origin,
  });
}
