/**
 * "What to print" (boards K1 to K3, K59, K60). Every choice goes into the draft at once, so there is
 * no Save and leaving never asks.
 */
import {
  Component,
  Injector,
  afterNextRender,
  computed,
  effect,
  inject,
  input,
  signal,
  viewChild,
  viewChildren,
} from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { map } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import type { QueueItem } from '../../../core/api/quick-contracts';
import { createResource } from '../../../core/data/resource';
import { Connection } from '../../../core/shell/connection';
import { Viewport } from '../../../core/shell/viewport';
import { Button } from '../../../shared/ui/button/button';
import { EmptyState, LoadContent, LoadSkeleton, LoadState } from '../../../shared/ui/feedback';
import { SubmitFeedback, SubmitFeedbackDirective, SubmitSummary } from '../../../shared/ui/forms';
import { QueueActions } from '../add-models/queue-actions';
import { QueueApi } from '../add-models/queue-api';
import { CalculateRun } from '../add-models/calculate-run';
import {
  PartsChoice,
  type PartsDone,
  type PartsValue,
  freshParts,
} from '../add-models/parts-choice';
import { plannerLinks } from '../data/planner-links';
import { keepProjectsFresh } from '../data/read-projects';
import { PlannerClock } from '../rules/planner-clock';
import { DraftActions } from './draft-actions';
import { ProjectSection } from './project-section';

type EditView = components['schemas']['EditView'];
type EditProject = components['schemas']['EditProjectView'];

@Component({
  selector: 'app-planner-edit-page',
  imports: [
    Button,
    CalculateRun,
    EmptyState,
    LoadContent,
    LoadSkeleton,
    LoadState,
    PartsChoice,
    ProjectSection,
    QueueActions,
    RouterLink,
    SubmitFeedbackDirective,
    SubmitSummary,
  ],
  templateUrl: './edit-page.html',
  host: { class: 'block' },
})
export class EditPage {
  private readonly api = inject(ApiClient);

  private readonly queueApi = inject(QueueApi);

  private readonly router = inject(Router);

  private readonly injector = inject(Injector);

  private readonly draft = inject(DraftActions);

  protected readonly connection = inject(Connection);

  protected readonly viewport = inject(Viewport);

  /** `?project=` of the address. */
  readonly project = input<string>();

  protected readonly addLink = plannerLinks.addModels;

  protected readonly planLink = plannerLinks.plan;

  protected readonly view = createResource<boolean, EditView>({
    params: () => true,
    load: () => this.api.get('/api/v1/planner/edit'),
  });

  protected readonly queue = createResource({
    params: () => true,
    load: () => this.queueApi.get('/api/v1/planner/queue'),
    keepPrevious: true,
  });

  protected readonly byProject = computed(
    () => new Map(this.queue.data()?.map((item) => [item.project_id, item])),
  );

  protected readonly waiting = computed(
    () => this.queue.data()?.filter((item) => !item.project_id) ?? [],
  );

  protected readonly recent = signal<QueueItem | undefined>(undefined);

  protected remember(item: QueueItem | undefined): void {
    this.recent.set(item?.state === 'removed' || item?.state === 'complete' ? item : undefined);
  }

  protected readonly feedback = new SubmitFeedback({
    validate: () => {
      if (this.connection.isOffline()) {
        return [{ message: 'Connect to see the new plan.' }];
      }
      const view = this.view.data();
      if (view?.can_calculate) {
        return [];
      }
      const message = view?.projects.length
        ? 'Change a plate or add a model to see a new plan.'
        : 'Add a plate to see a time for it.';
      return [{ message }];
    },
    submit: () => this.seeNewPlan(),
  });

  protected readonly ordered = computed(() => {
    const projects = this.view.data()?.projects ?? [];
    const order = new Map(this.queue.data()?.map((item, index) => [item.project_id, index]));
    return [...projects].sort(
      (a, b) => (order.get(a.project_id) ?? Infinity) - (order.get(b.project_id) ?? Infinity),
    );
  });

  /** The project whose "Parts and colours" is open. */
  protected readonly parts = signal<EditProject | null>(null);

  /** Read again when it opens, so that an older choice is never preset. Null: it is closed. */
  protected readonly partsNow = createResource<string | undefined, EditProject | null>({
    params: () => this.parts()?.project_id,
    load: (id) =>
      this.api
        .get('/api/v1/planner/edit')
        .pipe(map((view) => view.projects.find((one) => one.project_id === id) ?? null)),
  });

  /** The stored choice with the draft. A part that it doesn't name stays open, and is asked. */
  protected readonly initialParts = computed<PartsValue>(() => {
    const project = this.partsNow.data();

    return {
      ...freshParts(),
      sets: project?.sets ?? 1,
      picks: Object.fromEntries(
        (project?.parts ?? []).map((part) => [part.part_id, part.is_included]),
      ),
    };
  });

  private readonly sections = viewChildren(ProjectSection);

  private readonly calculation = viewChild(CalculateRun);

  private hasScrolled = false;

  constructor() {
    inject(PlannerClock).ask();
    keepProjectsFresh(this.view);
    keepProjectsFresh(this.queue);

    effect(() => {
      const wanted = this.project();
      const sections = this.sections();

      if (!wanted || this.hasScrolled || sections.length === 0) {
        return;
      }

      this.hasScrolled = true;
      afterNextRender(
        () => sections.find((one) => one.project().project_id === wanted)?.focusTitle(),
        { injector: this.injector },
      );
    });
  }

  protected seeNewPlan(): void {
    this.calculation()?.start('plates_changed');
  }

  protected discard(): void {
    this.draft.discard(() => void this.router.navigateByUrl(plannerLinks.plan));
  }

  protected saveParts(done: PartsDone): void {
    const project = this.parts();

    if (!project) {
      return;
    }

    this.draft.change(
      {
        kind: 'parts',
        project_id: project.project_id,
        sets: done.value.sets,
        parts: done.parts.map((part) => ({ ...part })),
      },
      `the parts of ${project.name ?? 'this project'}`,
    );
    this.parts.set(null);
  }
}
