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
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { formatDate } from '../../../core/format/instant';
import { LoadContent, LoadState, Note } from '../../../shared/ui/feedback';
import { Icon } from '../../../shared/ui/icon/icon';
import { type MenuEntry, Surfaces, openMenu } from '../../../shared/ui/surface';
import { CalculateRun } from '../../planner/add-models/calculate-run';
import { PartsChoice, type PartsDone } from '../../planner/add-models/parts-choice';
import { plannerLinks } from '../../planner/data/planner-links';
import { modelLinks } from '../data/model-links';
import { ModelStore } from '../data/model-store';
import { failedText } from '../parts/part-words';
import { AnotherBuild } from './another-build';
import { type BuildRequest, BuildRequests, whenEnded } from './build-requests';
import {
  type PartProgress,
  buildText,
  isOpen,
  isUnfinished,
  partText,
  remainingText,
  otherPartsText,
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

@Component({
  selector: 'app-model-builds',
  imports: [
    AnotherBuild,
    CalculateRun,
    FailedPiece,
    Icon,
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

  private readonly surfaces = inject(Surfaces);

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

  private readonly failures = computed(() => {
    const build = this.build();
    const parts = this.store.detail.data()?.parts ?? [];
    const failures = new Map<string, string>();

    if (!build) {
      return failures;
    }

    for (const part of parts) {
      const latest = part.revisions
        .flatMap((revision) => revision.prints ?? [])
        .filter((print) => {
          if (print.copies_failed || (print.outcome === 'failed' && !print.copies_good)) {
            return print.project_id === build.project_id;
          }

          return (
            print.outcome === 'success' &&
            (print.copies_good ?? 0) > 0 &&
            (print.project_id === build.project_id ||
              build.progress.good_prints?.some(
                (one) =>
                  one.attempt_id === print.attempt_id && one.revision_id === print.revision_id,
              ))
          );
        })
        .sort((first, second) =>
          (second.finished_at ?? '').localeCompare(first.finished_at ?? ''),
        )[0];

      if (latest && (latest.copies_failed || latest.outcome === 'failed')) {
        failures.set(part.id, failedText(latest.finished_at));
      }
    }

    return failures;
  });

  protected remainingText(part: PartProgress): string {
    return remainingText(part, this.failures().get(part.part_id));
  }

  protected readonly isOpen = isOpen;

  protected readonly formatDate = formatDate;

  protected readonly panel = signal<Panel | null>(null);

  private readonly route = inject(ActivatedRoute);

  private readonly picked = signal<string | undefined>(
    this.route.snapshot.queryParamMap.get('build') ?? undefined,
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

  protected readonly builds = this.store.builds;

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

  protected readonly otherPartsText = computed(() => otherPartsText(this.finished(), this.extra()));

  protected openPartMenu(part: PartProgress, origin: EventTarget | null): void {
    if (!(origin instanceof HTMLElement)) {
      return;
    }

    const entries: MenuEntry[] = [
      { text: 'Print more of this part', run: () => this.openPanel('more', origin, part) },
    ];

    if (this.hasGoodPrint(part.part_id)) {
      entries.push({
        text: 'This one doesn’t work',
        run: () => this.openPanel('failed', origin, part),
      });
    }

    openMenu(this.surfaces, { title: this.partName(part), origin, entries });
  }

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

  protected hasGoodPrint(partId: string): boolean {
    return (this.goodPrints().get(partId) ?? []).length > 0;
  }

  /** Only the prints of this build, with as many pieces as belong to it. */
  protected printsOf(projectId: string, partId: string): readonly GoodPrint[] {
    const build = this.builds.data()?.find((one) => one.project_id === projectId);
    const ofBuild = build?.progress.good_prints ?? [];

    return (this.goodPrints().get(partId) ?? []).flatMap((print) => {
      const mine = ofBuild.find(
        (one) => one.attempt_id === print.attemptId && one.revision_id === print.revisionId,
      );

      return mine ? [{ ...print, good: mine.pieces }] : [];
    });
  }

  protected choose(projectId: string): void {
    this.picked.set(projectId);
    this.panel.set(null);
  }

  /** The header, a print in the history and "Add it and plan the prints" ask with `?plan=1`. */
  private readonly isPlanAsked = signal(false);

  private watchForAskedPlan(): void {
    this.route.queryParamMap.pipe(takeUntilDestroyed()).subscribe((params) => {
      if (!params.has('plan')) {
        return;
      }

      this.isPlanAsked.set(true);
      // Taken out of the address, so that asking again opens it again.
      void this.router.navigate([], {
        relativeTo: this.route,
        queryParams: { plan: null },
        queryParamsHandling: 'merge',
        replaceUrl: true,
      });
    });

    // Which panel it is depends on the builds, so it waits for them.
    effect(() => {
      const builds = this.builds.data();

      if (this.isPlanAsked() && builds && this.store.data()) {
        untracked(() => this.openAskedPlan(builds.some(isOpen)));
      }
    });
  }

  /** A first plan would add its sets to an open build: then it is "Build another one" (D10). */
  private openAskedPlan(hasOpenBuild: boolean): void {
    this.isPlanAsked.set(false);

    if (this.store.data()?.model.is_archived) {
      return;
    }

    if (hasOpenBuild) {
      this.openPanel('another', null);
      return;
    }

    this.openPanel('plan', null);
  }

  constructor() {
    this.watchForAskedPlan();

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
    afterNextRender(
      () => {
        const panel = this.element.nativeElement.querySelector<HTMLElement>('[data-build-panel]');
        const heading = panel?.querySelector<HTMLElement>('h3[tabindex="-1"]');

        (heading ?? panel)?.scrollIntoView?.({ block: 'center' });
        heading?.focus({ preventScroll: true });
      },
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
        return this.requests.of(`failed:${projectId}:${partId}`, 'Nothing was changed');
      case 'plan':
        return this.planRequest();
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
}
