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
import { createResource } from '../../../core/data/resource';
import { Connection } from '../../../core/shell/connection';
import { Viewport } from '../../../core/shell/viewport';
import { Button } from '../../../shared/ui/button/button';
import { EmptyState, LoadContent, LoadState } from '../../../shared/ui/feedback';
import { CalculateRun } from '../add-models/calculate-run';
import {
  PartsChoice,
  type PartsDone,
  type PartsValue,
  freshParts,
} from '../add-models/parts-choice';
import { plannerLinks } from '../data/planner-links';
import { keepProjectsFresh } from '../data/read-projects';
import { DraftActions } from './draft-actions';
import { ProjectSection } from './project-section';

type EditView = components['schemas']['EditView'];
type EditProject = components['schemas']['EditProjectView'];

interface PartsNow {
  projectId: string;

  draft: components['schemas']['DraftView'];
}

@Component({
  selector: 'app-planner-edit-page',
  imports: [
    Button,
    CalculateRun,
    EmptyState,
    LoadContent,
    LoadState,
    PartsChoice,
    ProjectSection,
    RouterLink,
  ],
  templateUrl: './edit-page.html',
  host: { class: 'block' },
})
export class EditPage {
  private readonly api = inject(ApiClient);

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

  /** The project whose "Parts and colours" is open. */
  protected readonly parts = signal<EditProject | null>(null);

  protected readonly partsNow = createResource<string | undefined, PartsNow>({
    params: () => this.parts()?.project_id,
    load: (id) =>
      this.api.get('/api/v1/planner/draft').pipe(map((draft) => ({ projectId: id!, draft }))),
  });

  /**
   * What the draft says about the parts. The server doesn't say which parts the project includes,
   * so nothing else is preset.
   */
  protected readonly initialParts = computed<PartsValue>(() => {
    const project = this.parts();
    const chosen = this.partsNow
      .data()
      ?.draft.changes.map((one) => one.change)
      .find((one) => one.kind === 'parts' && one.project_id === project?.project_id);
    const drafted = chosen?.kind === 'parts' ? chosen : null;

    return {
      ...freshParts(),
      sets: drafted?.sets ?? project?.sets ?? 1,
      picks: Object.fromEntries(
        (drafted?.parts ?? []).map((part) => [part.part_id, part.is_included]),
      ),
    };
  });

  private readonly sections = viewChildren(ProjectSection);

  private readonly calculation = viewChild(CalculateRun);

  private hasScrolled = false;

  constructor() {
    keepProjectsFresh(this.view);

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
