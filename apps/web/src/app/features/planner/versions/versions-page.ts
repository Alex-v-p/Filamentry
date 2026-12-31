import { Component, computed, inject, input, signal } from '@angular/core';
import { Router, RouterLink } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { createResource } from '../../../core/data/resource';
import { Connection } from '../../../core/shell/connection';
import { Viewport } from '../../../core/shell/viewport';
import { Button } from '../../../shared/ui/button/button';
import {
  LoadContent,
  LoadEmpty,
  LoadSkeleton,
  LoadState,
  SkeletonRows,
  Status,
} from '../../../shared/ui/feedback';
import { plannerLinks } from '../data/planner-links';
import { comparesTwoClocks } from '../proposal/words';
import { CalculationOutcome } from '../rules/calculation-outcome';
import { CalculationRun } from '../rules/calculation-run';
import {
  createWhen,
  gramsWords,
  plateName,
  swapHours,
  timelineBars,
  timelineWords,
} from '../rules/plan-words';
import { DayTimeline } from '../timeline/day-timeline';
import { CalendarFile } from './calendar-file';
import { differenceWords, movesShown, stateWords, versionName } from './version-words';

type VersionView = components['schemas']['VersionView'];

type Versions = components['schemas']['Page_PlanSummaryView_'];

const PAGE = 24;

/** Earlier versions and the calendar file (boards K20 and K21). Looking changes nothing. */
@Component({
  selector: 'app-planner-versions-page',
  imports: [
    Button,
    CalculationOutcome,
    CalendarFile,
    DayTimeline,
    LoadContent,
    LoadEmpty,
    LoadSkeleton,
    LoadState,
    RouterLink,
    SkeletonRows,
    Status,
  ],
  providers: [CalculationRun],
  templateUrl: './versions-page.html',
  host: { class: 'block' },
})
export class VersionsPage {
  private readonly api = inject(ApiClient);

  private readonly router = inject(Router);

  private readonly run = inject(CalculationRun);

  protected readonly connection = inject(Connection);

  protected readonly viewport = inject(Viewport);

  /** From the address; without it the newest one. */
  readonly version = input<string>();

  protected readonly planner = plannerLinks.plan;

  protected readonly when = createWhen();

  protected readonly plateName = plateName;

  protected readonly stateWords = stateWords;

  protected readonly versionName = versionName;

  protected readonly difference = differenceWords;

  protected readonly movesShown = movesShown;

  protected readonly grams = gramsWords;

  protected readonly bars = timelineBars;

  protected readonly hours = swapHours;

  protected readonly busy = this.run.busy;

  private readonly wanted = signal(PAGE);

  protected readonly list = createResource<number, Versions>({
    params: () => this.wanted(),
    load: (limit) => this.api.get('/api/v1/planner/versions', { query: { limit } }),
    isEmpty: (page) => page.total === 0,
    keepPrevious: true,
  });

  protected readonly selectedId = computed(
    () => this.version() ?? this.list.data()?.items[0]?.plan_id,
  );

  protected readonly detail = createResource<string, VersionView>({
    params: () => this.selectedId(),
    load: (planId) =>
      this.api.get('/api/v1/planner/versions/{plan_id}', { path: { plan_id: planId } }),
  });

  protected readonly hasAccepted = computed(
    () => this.list.data()?.items.some((one) => one.state === 'accepted') ?? false,
  );

  protected twoClocks(version: VersionView): boolean {
    return comparesTwoClocks(version.causes);
  }

  protected select(planId: string): void {
    void this.router.navigateByUrl(plannerLinks.version(planId));
  }

  protected showMore(): void {
    this.wanted.update((count) => count + PAGE);
  }

  protected words(version: VersionView): string {
    return timelineWords(version.rows, this.when);
  }

  protected proposeAgain(version: VersionView): void {
    this.run.start((idempotencyKey) =>
      this.api.post('/api/v1/planner/versions/{plan_id}/propose', {
        path: { plan_id: version.summary.plan_id },
        idempotencyKey,
      }),
    );
  }

  /** For a plan that was turned down. */
  protected calculateAgain(): void {
    this.run.start((idempotencyKey) =>
      this.api.post('/api/v1/planner/calculations', {
        body: { cause: 'calculated_again' },
        idempotencyKey,
      }),
    );
  }
}
