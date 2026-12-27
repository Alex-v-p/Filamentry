/**
 * The builds of a model with several parts, on its page (docs/design/D10.md): how far the chosen
 * build is, what is left of it (Q11, Q18), a finished one (Q14), and the ways to plan the first
 * build (Q21), another one (Q15), more of one part (Q12) or to take a bad piece out (Q22).
 */
import { NgTemplateOutlet } from '@angular/common';
import {
  Component,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  inject,
  signal,
} from '@angular/core';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { forkJoin, map } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { createResource } from '../../../core/data/resource';
import { formatDate } from '../../../core/format/instant';
import { LoadContent, LoadState, Note } from '../../../shared/ui/feedback';
import { CalculateRun } from '../../planner/add-models/calculate-run';
import { PartsChoice, type PartsDone } from '../../planner/add-models/parts-choice';
import { plannerLinks } from '../../planner/data/planner-links';
import { modelLinks } from '../data/model-links';
import { ModelStore } from '../data/model-store';
import { AnotherBuild } from './another-build';
import { type BuildRequest, BuildRequests, whenEnded } from './build-requests';
import {
  type Build,
  type PartProgress,
  buildText,
  isOpen,
  isUnfinished,
  partText,
  piecesText,
  platesText,
} from './build-words';
import { FailedPiece, type GoodPrint } from './failed-piece';
import { PrintMore } from './print-more';
import { RevisionQuestion } from './revision-question';

type PanelKind = 'plan' | 'another' | 'more' | 'failed';

/** The open panel. It keeps what it was opened for, also when the builds are read again. */
interface Panel {
  kind: PanelKind;

  projectId: string;

  partId: string;

  name: string;

  request: BuildRequest<any, any> | null;
}

type ModelsAdded = components['schemas']['ModelsAdded'];

/** ASSUMPTION(builds-list): a model has at most this many builds among the newest of each list. */
const MOST_LISTED = 200;

@Component({
  selector: 'app-model-builds',
  imports: [
    AnotherBuild,
    CalculateRun,
    FailedPiece,
    LoadContent,
    LoadState,
    NgTemplateOutlet,
    Note,
    PartsChoice,
    PrintMore,
    RevisionQuestion,
    RouterLink,
  ],
  templateUrl: './model-builds.html',
  host: { class: 'block' },
})
export class ModelBuilds {
  private readonly api = inject(ApiClient);

  private readonly router = inject(Router);

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef);

  protected readonly store = inject(ModelStore);

  private readonly requests = inject(BuildRequests);

  private readonly injector = inject(Injector);

  protected readonly planLink = plannerLinks.plan;

  protected readonly printsLink = modelLinks.prints;

  protected readonly buildText = buildText;

  protected readonly piecesText = piecesText;

  protected readonly platesText = platesText;

  protected readonly partText = partText;

  protected readonly isOpen = isOpen;

  protected readonly formatDate = formatDate;

  protected readonly panel = signal<Panel | null>(null);

  private readonly picked = signal<string | undefined>(
    inject(ActivatedRoute).snapshot.queryParamMap.get('build') ?? undefined,
  );

  protected readonly isFirstAdded = signal(false);

  protected readonly planRequest = computed(() =>
    this.requests.of<unknown, ModelsAdded>(`plan:${this.store.modelId()}`, 'Nothing is planned'),
  );

  /** Each opening is an object of its own, so it always starts a new component. */
  protected readonly openPanels = computed(() => {
    const panel = this.panel();

    return panel && panel.kind !== 'plan' ? [panel] : [];
  });

  /** Read again with each read of the model page, also when the model itself is unchanged. */
  protected readonly builds = createResource({
    params: () => {
      const data = this.store.data();

      return data ? { id: data.model.id, readAt: this.store.page.updatedAt() } : undefined;
    },
    load: ({ id }) =>
      forkJoin([this.list('open'), this.list('finished')]).pipe(
        map(([open, closed]) => [...open, ...closed].filter((build) => build.model_id === id)),
      ),
    keepPrevious: true,
  });

  /** The one in the address or the menu, else the newest open one, else the newest. */
  protected readonly build = computed(() => {
    const builds = this.builds.data() ?? [];

    return builds.find((build) => build.project_id === this.picked()) ?? builds[0];
  });

  private readonly needed = computed(() =>
    (this.build()?.progress.parts ?? []).filter((part) => part.kind === 'needed'),
  );

  protected readonly unfinished = computed(() => this.needed().filter(isUnfinished));

  protected readonly finished = computed(() => this.needed().filter((part) => !isUnfinished(part)));

  /** Test prints and optional parts, which a build doesn't wait for. */
  protected readonly extra = computed(() =>
    (this.build()?.progress.parts ?? []).filter((part) => part.kind !== 'needed'),
  );

  private readonly goodPrints = computed(() => {
    const byPart = new Map<string, GoodPrint[]>();

    for (const part of this.store.detail.data()?.parts ?? []) {
      const prints = part.revisions.flatMap((revision) =>
        revision.prints.flatMap((print) =>
          print.attempt_id && print.revision_id && print.copies_good
            ? [
                {
                  attemptId: print.attempt_id,
                  revisionId: print.revision_id,
                  good: print.copies_good,
                  finishedAt: print.finished_at,
                },
              ]
            : [],
        ),
      );

      prints.sort((first, second) =>
        (second.finishedAt ?? '').localeCompare(first.finishedAt ?? ''),
      );
      byPart.set(part.id, prints);
    }

    return byPart;
  });

  protected printsOf(partId: string): readonly GoodPrint[] {
    return this.goodPrints().get(partId) ?? [];
  }

  protected choose(projectId: string): void {
    this.picked.set(projectId);
    this.panel.set(null);
  }

  constructor() {
    whenEnded(
      () => this.planRequest(),
      (end) => {
        if (end.kind === 'refused') {
          return;
        }

        this.reload();

        if (end.saved?.has_accepted_plan) {
          void this.router.navigateByUrl(plannerLinks.plan);
        } else {
          this.panel.set(null);
          this.isFirstAdded.set(true);
        }
      },
    );
  }

  protected openPanel(kind: PanelKind, origin: EventTarget | null, part?: PartProgress): void {
    this.origin = origin as HTMLElement | null;

    const projectId = this.build()?.project_id ?? '';
    const partId = part?.part_id ?? '';
    const request = this.requestFor(kind, projectId, partId);

    request?.dismiss();
    this.panel.set({
      kind,
      projectId,
      partId,
      name: part ? this.partName(part) : '',
      request,
    });
    // Focusing the heading also scrolls the panel into view.
    afterNextRender(
      () => this.element.nativeElement.querySelector<HTMLElement>('h3[tabindex="-1"]')?.focus(),
      { injector: this.injector },
    );
  }

  private requestFor(kind: PanelKind, projectId: string, partId: string) {
    const modelId = this.store.modelId();

    switch (kind) {
      case 'another':
        return this.requests.of(`another:${modelId}`, 'Nothing is planned');
      case 'more':
        return this.requests.of(`more:${projectId}:${partId}`, 'Nothing was added');
      case 'failed':
        return this.requests.of(`failed:${modelId}:${partId}`, 'Nothing was changed');
      default:
        return null;
    }
  }

  /** Back to the button that opened it. */
  protected closePanel(): void {
    this.panel.set(null);
    setTimeout(() => this.origin?.isConnected && this.origin.focus());
  }

  private origin: HTMLElement | null = null;

  protected reload(): void {
    this.store.reload();
  }

  protected partName(part: PartProgress): string {
    return part.name ?? 'Unnamed part';
  }

  /** "Make a plan" of the first build. Nothing is reserved. */
  protected async plan(done: PartsDone): Promise<void> {
    const body = {
      models: [
        {
          model_id: this.store.modelId()!,
          sets: done.value.sets,
          parts: done.parts,
          printed_before: done.answers,
          is_another_one: false,
        },
      ],
    };

    await this.planRequest().send(body, (idempotencyKey) =>
      this.api.post('/api/v1/planner/projects', { body, idempotencyKey }),
    );
  }

  private list(show: 'open' | 'finished') {
    return this.api
      .get('/api/v1/planner/projects', { query: { show, sort: 'newest', limit: MOST_LISTED } })
      .pipe(map((page): Build[] => page.items));
  }
}
