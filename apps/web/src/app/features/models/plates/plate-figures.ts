/**
 * One plate's figures: the ones in use, the ones that aren't, and their buttons (D2, "Figures and
 * plates on this page"). `PlateFigures` is the row "Estimate" of Details; `PlateFigureList` is the
 * same for one plate that the caller already has.
 */
import { NgTemplateOutlet } from '@angular/common';
import {
  Component,
  DestroyRef,
  computed,
  effect,
  inject,
  input,
  output,
  signal,
  untracked,
} from '@angular/core';
import { Observable } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { createResource } from '../../../core/data/resource';
import { randomId } from '../../../core/api/random-id';
import { ApiProblem } from '../../../core/api/problem';
import { Connection } from '../../../core/shell/connection';
import { formatDuration } from '../../../core/format/duration';
import { formatGrams } from '../../../core/format/grams';
import { colourWords } from '../../../shared/estimate/estimate-values';
import { verdictLines } from '../../../shared/figures/figure-words';
import { Button } from '../../../shared/ui/button/button';
import { Status } from '../../../shared/ui/feedback';
import { Surfaces } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { openAttach } from '../adding/add-drawer';
import { ModelStore } from '../data/model-store';
import { ProjectAnswer, ProjectQuestion } from '../../../shared/adding/project-question';
import { FileRow, SliceFirstNote } from '../files/file-actions';
import { FigureDecision, PrintMemory } from '../print-again/print-memory';
import { openEstimate } from './estimate-dialog';
import { FiguresPlan, planLines } from './figures-plan';
import { FigureRows, figureRows } from './figure-rows';
import { PlateFiguresData, revisionPlates } from './plate-data';

/** Without it the row "Estimate" stays closed. */
export const PLATE_FIGURES_IS_BUILT = true;

const EMPTY_GRAMS_NOTE = {
  old: 'The grams are from an older slice.',
  not_confirmed: 'The grams are from a slice that hasn’t been confirmed.',
  couldnt_compare: 'The slice couldn’t be compared with this plate.',
  incomplete: 'The grams are missing or need to be checked.',
};

@Component({
  selector: 'app-plate-figure-list',
  imports: [Button, FiguresPlan, NgTemplateOutlet, ProjectQuestion, SliceFirstNote, Status],
  host: { class: 'col', '[class.g4]': 'compact()', '[class.g12]': '!compact()' },
  template: `
    <ng-template #numbers let-figures>
      <div class="row wrap g8">
        @if (figures.total) {
          <b class="num">{{ figures.total }}</b>
        } @else if (compact()) {
          @for (line of figures.colours; track $index) {
            <span class="s num">{{ line }}</span>
          }
        }

        @if (figures.set.duration_s === null) {
          <span class="s m">Time unknown</span>
        } @else {
          <span class="num">{{ figures.time }}</span>
        }

        <app-status
          [kind]="figures.state.kind"
          [icon]="figures.state.icon"
          [words]="figures.state.word"
        />

        @if (figures.set.shape_not_checked) {
          <span class="s text-warn">Shape not checked</span>
        }
      </div>
    </ng-template>

    @if (compact()) {
      @if (current(); as figures) {
        <ng-container
          [ngTemplateOutlet]="numbers"
          [ngTemplateOutletContext]="{ $implicit: figures }"
        />
      } @else {
        <p class="s m">No estimate yet</p>
      }

      @if (attention(); as reason) {
        <p class="s text-warn">{{ reason }}</p>
      }

      @for (warning of planWarnings(); track warning.text) {
        <p class="s text-warn">{{ warning.text }}</p>
      }

      @if (hasUnconfirmedBeside()) {
        <p class="s text-warn">Confirm the new estimate in Details.</p>
      }

      @if (isTimeMissing()) {
        <button
          type="button"
          class="link min-h-11 self-start"
          [disabled]="connection.isOffline() || isBusy()"
          (click)="enter($event, true)"
        >
          Add print time
        </button>
      }

      <details>
        <summary
          class="link min-h-11 content-center"
          [attr.aria-label]="'Details for plate ' + plate().number"
        >
          Details
        </summary>
        <div class="col g12 pt-2">
          <ng-content />
          <ng-container [ngTemplateOutlet]="details" />
        </div>
      </details>
    } @else {
      <ng-container [ngTemplateOutlet]="details" />
    }

    <ng-template #details>
      @if (current(); as figures) {
        <div class="col g4">
          @if (!compact()) {
            <ng-container
              [ngTemplateOutlet]="numbers"
              [ngTemplateOutletContext]="{ $implicit: figures }"
            />
          }

          @if (!compact() || figures.total) {
            @for (line of figures.colours; track $index) {
              <span class="s num">{{ line }}</span>
            }
          }

          <span class="s m [overflow-wrap:anywhere]">{{ figures.source }}</span>

          @for (line of figures.lines; track $index) {
            <span class="s m">{{ line }}</span>
          }
        </div>
      } @else {
        <p class="m">None yet</p>
      }

      @for (figures of others(); track figures.id) {
        <div class="col g4 border-line border-t pt-3">
          <span class="s">
            <b>{{ figures.set.summary.state === 'old' ? 'Old estimate' : 'Not used yet' }}</b>
          </span>

          <div class="row wrap g12" [class.line-through]="figures.set.summary.state === 'old'">
            @if (figures.total) {
              <span class="num">{{ figures.total }}</span>
            }

            <span [class]="figures.set.duration_s === null ? 's m' : 'num'">{{
              figures.time
            }}</span>

            @if (figures.set.shape_not_checked) {
              <span class="s text-warn">Shape not checked</span>
            }
          </div>

          @for (line of figures.colours; track $index) {
            <span class="s num">{{ line }}</span>
          }

          <span class="s m [overflow-wrap:anywhere]">{{ figures.source }}</span>

          @for (line of figures.lines; track $index) {
            <span class="s m">{{ line }}</span>
          }

          @if (figures.set.summary.state === 'current') {
            <button
              appButton
              small
              class="self-start"
              [busy]="isBusy()"
              (click)="use(figures, $event.currentTarget)"
            >
              Use these figures
            </button>
          }

          @if (figures.set.summary.state === 'not_confirmed') {
            <button
              appButton
              small
              class="self-start"
              [busy]="isBusy()"
              (click)="confirm(figures, $event.currentTarget)"
            >
              I sliced it as it is now
            </button>
          }
        </div>
      }

      @if (inPlan.problem()) {
        <p class="s m">
          Your plan didn’t load.
          <button type="button" class="link" (click)="inPlan.reload()">Try again</button>
        </p>
      } @else if (inPlan.data()?.plan; as effect) {
        <app-figures-plan [effects]="[effect]" />
      }

      @if (currentNotConfirmed(); as figures) {
        <button
          appButton
          small
          class="self-start"
          [busy]="isBusy()"
          (click)="confirm(figures, $event.currentTarget)"
        >
          I sliced it as it is now
        </button>
      }

      @if (question(); as question) {
        <app-project-question
          code="which_project"
          (answered)="answerProject($event, question.new_file_id)"
        />
      }

      @if (asksShape(); as set) {
        <app-project-question
          code="shape_sliced"
          (answered)="answerShape($event, set.estimate_id)"
        />
      }

      @if (sliceFirst(); as file) {
        <app-slice-first [file]="file.file" />
      }

      <div class="row wrap g8">
        <button
          type="button"
          class="btn sm"
          [disabled]="connection.isOffline() || isBusy()"
          (click)="attach($event)"
        >
          Attach sliced file
        </button>

        <button
          type="button"
          class="btn sm quiet"
          [disabled]="connection.isOffline() || isBusy()"
          (click)="enter($event, !compact() && isTimeMissing())"
        >
          {{
            isTimeMissing() && !compact()
              ? 'Add print time'
              : current()
                ? 'Change estimate'
                : 'Enter estimate'
          }}
        </button>
      </div>
    </ng-template>
  `,
})
export class PlateFigureList {
  readonly modelId = input.required<string>();

  readonly revisionId = input.required<string | null>();

  readonly plate = input.required<PlateFiguresData>();

  readonly files = input.required<readonly FileRow[]>();

  readonly compact = input(false);

  readonly changed = output<void>();

  protected readonly connection = inject(Connection);

  private readonly api = inject(ApiClient);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  private readonly memory = inject(PrintMemory);

  private readonly destroyRef = inject(DestroyRef);

  private readonly isAnsweringQuestion = signal(false);

  protected readonly isBusy = computed(
    () => this.isAnsweringQuestion() || this.memory.isPlateSaving(this.plate().plate_id),
  );

  private readonly store = inject(ModelStore, { optional: true });

  /**
   * Read again whenever the plate is, because new figures change what they mean for the plan.
   * The answer about earlier figures is not kept: it would stand beside the new ones.
   */
  protected readonly inPlan = createResource({
    params: () => {
      const plate = this.plate();

      return plate.figures || plate.beside.length > 0 ? { plate } : undefined;
    },
    load: ({ plate }) =>
      this.api.get('/api/v1/imports/plates/{plate_id}', { path: { plate_id: plate.plate_id } }),
  });

  protected readonly current = computed(() => {
    const set = this.plate().figures;

    return set ? figureRows(set, this.files()) : null;
  });

  protected readonly isTimeMissing = computed(() => this.current()?.set.duration_s == null);

  protected readonly others = computed(() =>
    this.plate().beside.map((set) => figureRows(set, this.files())),
  );

  protected readonly hasUnconfirmedBeside = computed(() =>
    this.plate().beside.some((set) => set.summary.state === 'not_confirmed'),
  );

  protected readonly currentNotConfirmed = computed(() => {
    const figures = this.current();

    return figures?.set.summary.state === 'not_confirmed' ? figures : null;
  });

  protected readonly question = computed(() => this.plate().project_questions[0] ?? null);

  protected readonly asksShape = computed(() => {
    const plate = this.plate();
    const sets = plate.figures ? [plate.figures, ...plate.beside] : plate.beside;

    return sets.find((set) => set.asks_shape)?.summary ?? null;
  });

  /** Only when what is shown can't be printed as it is. */
  protected readonly sliceFirst = computed(() => {
    const figures = this.current();
    const next = this.plate().slice_first;
    const isSliced =
      figures?.set.summary.state === 'current' &&
      ['project_3mf', 'sliced_3mf'].includes(figures.set.summary.origin);

    if (!next || isSliced) {
      return null;
    }

    return { file: this.files().find((file) => file.id === next.model_file_id) ?? null };
  });

  protected readonly attention = computed(() => {
    const figures = this.current();
    const set = figures?.set;

    if (this.question()) {
      return 'Choose which project file to use.';
    }

    if (this.asksShape()) {
      return 'Confirm which shape was sliced.';
    }

    if (this.sliceFirst()) {
      return 'Add a sliced file for this plate.';
    }

    if (!set) {
      if (this.hasUnconfirmedBeside()) {
        return null;
      }

      return this.others().length ? 'Choose or confirm an estimate in Details.' : null;
    }

    if (set.conflicts.length) {
      return 'The figures in the sliced file disagree.';
    }

    if (set.summary.state !== 'current') {
      return (
        verdictLines(set.verdict)[0] ??
        (set.summary.state === 'not_confirmed'
          ? 'Confirm that the file was sliced as it is now.'
          : 'Check the estimate for this plate.')
      );
    }

    if (set.colour_change_waste === 'probably_missing') {
      return 'Filament flushed between colours is probably not included.';
    }

    return null;
  });

  protected readonly planWarnings = computed(() => {
    const plan = this.inPlan.data()?.plan;

    return plan ? planLines([plan]).filter((line) => line.isWarning) : [];
  });

  /** The plan or a spool may have changed elsewhere: read it again when the page is. */
  constructor() {
    let lastReadAt: number | null = null;

    effect(() => {
      const readAt = this.store?.page.updatedAt() ?? null;

      if (readAt !== null && lastReadAt !== null && readAt !== lastReadAt) {
        untracked(() => this.inPlan.reload());
      }

      lastReadAt = readAt ?? lastReadAt;
    });

    effect(() => {
      if (this.memory.restored()) {
        const plateId = this.plate().plate_id;
        const modelId = this.modelId();

        untracked(() =>
          this.memory.resumePlateDecision(modelId, plateId, this.afterDecision(plateId)),
        );
      }
    });
  }

  protected confirm(figures: FigureRows, control: EventTarget | null): void {
    this.saveDecision(
      {
        action: 'confirm',
        estimateId: figures.id,
        body: { outcome_key: figures.set.outcome_key, also: [] },
      },
      control,
    );
  }

  protected use(figures: FigureRows, control: EventTarget | null): void {
    this.saveDecision({ action: 'use', estimateId: figures.id }, control);
  }

  private saveDecision(request: FigureDecision, control: EventTarget | null): void {
    if (!(control instanceof HTMLElement) || this.isBusy() || this.connection.isOffline()) {
      return;
    }

    const plateId = this.plate().plate_id;

    this.memory.savePlateDecision(
      this.modelId(),
      plateId,
      request,
      this.afterDecision(plateId),
      control,
    );
  }

  private afterDecision(plateId: string): () => void {
    return () => {
      if (!this.destroyRef.destroyed && this.plate().plate_id === plateId) {
        this.changed.emit();
      }
    };
  }

  protected answerProject(answer: ProjectAnswer, newFileId: string): void {
    if (!('which_project' in answer) || answer.which_project === 'later') {
      return;
    }

    this.send('Saved', () =>
      this.api.post('/api/v1/imports/plates/{plate_id}/project-answer', {
        path: { plate_id: this.plate().plate_id },
        body: { new_file_id: newFileId, is_new_file: answer.which_project === 'new' },
        idempotencyKey: randomId(),
      }),
    );
  }

  protected answerShape(answer: ProjectAnswer, estimateId: string): void {
    if (!('shape_sliced' in answer)) {
      return;
    }

    this.send('Saved', () =>
      this.api.post('/api/v1/imports/figures/{estimate_id}/shape-answer', {
        path: { estimate_id: estimateId },
        body: { answer: answer.shape_sliced },
        idempotencyKey: randomId(),
      }),
    );
  }

  protected attach(event: Event): void {
    openAttach(
      this.surfaces,
      {
        modelId: this.modelId(),
        revisionId: this.revisionId(),
        plateId: this.plate().plate_id,
      },
      event.currentTarget as HTMLElement,
    );
  }

  protected enter(event: Event, addTime: boolean): void {
    const plate = this.plate();

    const before = plate.figures;
    const gramsState = before?.state_of_grams;
    const fillGrams = addTime ? gramsState === 'current' : before?.summary.origin === 'typed';
    const figures = fillGrams ? before : null;

    openEstimate(
      this.surfaces,
      {
        addTime,
        keepGrams: addTime && !!figures && figures.summary.origin !== 'typed',
        emptyGramsNote:
          addTime && gramsState && gramsState !== 'current'
            ? EMPTY_GRAMS_NOTE[gramsState]
            : undefined,
        typed: figures
          ? [
              {
                plate: plate.plate_id,
                channels: figures.channels,
                not_used: figures.not_used,
                duration_s: figures.duration_s,
                total_grams: figures.total_grams,
                grams_include_waste: figures.grams_include_waste,
              },
            ]
          : [],
        plate: {
          key: plate.plate_id,
          title: plate.name || `Plate ${plate.number}`,
          colours: plate.figures?.channels ?? [],
        },
        saved: () => this.changed.emit(),
      },
      event.currentTarget as HTMLElement,
    );
  }

  private send(done: string, request: () => Observable<unknown>): void {
    if (this.isBusy()) {
      return;
    }

    this.isAnsweringQuestion.set(true);
    request().subscribe({
      next: () => {
        this.isAnsweringQuestion.set(false);
        this.toasts.success(done);
        this.changed.emit();
      },
      error: (error: unknown) => {
        const problem = ApiProblem.from(error);

        this.isAnsweringQuestion.set(false);
        this.toasts.error(
          problem.isConnectionProblem ? 'No answer. Check and try again.' : problem.detail,
        );
        this.changed.emit();
      },
    });
  }
}

type FiguresTotal = components['schemas']['FiguresTotal'];

/** A part of the plates is never shown as all of them. */
function totalGrams(total: FiguresTotal): string {
  const missing = total.plates_without_grams
    ? ` (${plateCount(total.plates_without_grams)} without grams)`
    : '';

  if (total.kind === 'per_colour') {
    const colours = total.per_colour.map(
      (colour) =>
        `${colourWords({ ...colour, channel: 0 })}: ${formatGrams(colour.grams) ?? 'Unknown'}`,
    );

    return `${colours.join(', ')}, without colour-change waste${missing}`;
  }

  const grams = formatGrams(total.grams);

  if (total.kind === 'unknown' || grams === null) {
    return 'Grams unknown';
  }

  return total.kind === 'at_least' ? `at least ${grams}${missing}` : grams;
}

function totalTime(total: FiguresTotal): string {
  const time = formatDuration(total.duration_s);
  const missing = total.plates_without_time;

  if (time === null) {
    return 'Time unknown';
  }

  return missing ? `at least ${time} (${plateCount(missing)} without time)` : time;
}

function plateCount(count: number): string {
  return count === 1 ? '1 plate' : `${count} plates`;
}

@Component({
  selector: 'app-plate-figures',
  imports: [PlateFigureList],
  host: { class: 'block' },
  template: `
    @if (only(); as plate) {
      <app-plate-figure-list
        [modelId]="modelId()"
        [revisionId]="revisionId()"
        [plate]="plate"
        [files]="data.data()!.files"
        (changed)="refresh()"
      />
    } @else if (total(); as total) {
      <span class="num">{{ total }}</span>
    } @else if (data.problem()) {
      <span class="s m">The figures didn’t load.</span>
      <button type="button" class="link" (click)="data.reload()">Try again</button>
    } @else if (data.data()) {
      <span>None yet</span>
    }
  `,
})
export class PlateFigures {
  readonly modelId = input.required<string>();

  readonly revisionId = input.required<string | null>();

  /** Something of the model was saved: the page reads it again. */
  readonly changed = output<void>();

  protected readonly data = revisionPlates(
    () => this.modelId(),
    () => this.revisionId(),
  );

  protected readonly only = computed(() => {
    const plates = this.data.data()?.plates;

    return plates?.length === 1 ? plates[0] : null;
  });

  /** With several plates each has its own row in "Plates": here only what they need together. */
  protected readonly total = computed(() => {
    const data = this.data.data();

    if (!data || data.plates.length < 2) {
      return null;
    }

    const { total } = data;

    return `${data.plates.length} plates, ${totalGrams(total)}, ${totalTime(total)}`;
  });

  protected refresh(): void {
    this.data.reload();
    this.changed.emit();
  }
}
