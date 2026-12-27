/**
 * One plate's figures: the ones in use, the ones that aren't, and their buttons (D2, "Figures and
 * plates on this page"). `PlateFigures` is the row "Estimate" of Details; `PlateFigureList` is the
 * same for one plate that the caller already has.
 */
import { Component, computed, inject, input, output, signal } from '@angular/core';
import { Observable } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { randomId } from '../../../core/api/random-id';
import { ApiProblem } from '../../../core/api/problem';
import { Connection } from '../../../core/shell/connection';
import { formatDuration } from '../../../core/format/duration';
import { formatGrams } from '../../../core/format/grams';
import { Status } from '../../../shared/ui/feedback';
import { Surfaces } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { openAttach } from '../adding/add-drawer';
import { ProjectAnswer, ProjectQuestion } from '../../../shared/adding/project-question';
import { FileRow, SliceFirstNote } from '../files/file-actions';
import { openEstimate } from './estimate-dialog';
import { FigureRows, figureRows } from './figure-rows';
import { PlateFiguresData, revisionPlates } from './plate-data';

/** Without it the row "Estimate" stays closed. */
export const PLATE_FIGURES_IS_BUILT = true;

@Component({
  selector: 'app-plate-figure-list',
  imports: [ProjectQuestion, SliceFirstNote, Status],
  host: { class: 'col g12' },
  template: `
    @if (current(); as figures) {
      <div class="col g4">
        <div class="row wrap g12">
          @if (figures.total) {
            <b class="num">{{ figures.total }}</b>
          }

          <span class="num">{{ figures.time }}</span>

          <app-status
            [kind]="figures.state.kind"
            [icon]="figures.state.icon"
            [words]="figures.state.word"
          />
        </div>

        @for (line of figures.colours; track $index) {
          <span class="s num">{{ line }}</span>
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

          <span class="num">{{ figures.time }}</span>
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
            type="button"
            class="btn sm self-start"
            [disabled]="isBusy()"
            (click)="use(figures)"
          >
            Use these figures
          </button>
        }

        @if (figures.set.summary.state === 'not_confirmed') {
          <button
            type="button"
            class="btn sm self-start"
            [disabled]="isBusy()"
            (click)="confirm(figures)"
          >
            I sliced it as it is now
          </button>
        }
      </div>
    }

    @if (currentNotConfirmed(); as figures) {
      <button
        type="button"
        class="btn sm self-start"
        [disabled]="isBusy()"
        (click)="confirm(figures)"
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
      <app-project-question code="shape_sliced" (answered)="answerShape($event, set.estimate_id)" />
    }

    @if (sliceFirst(); as file) {
      <app-slice-first [file]="file.file" />
    }

    <div class="row wrap g8">
      <button
        type="button"
        class="btn sm"
        [disabled]="connection.isOffline()"
        (click)="attach($event)"
      >
        Attach sliced file
      </button>

      <button
        type="button"
        class="btn sm quiet"
        [disabled]="connection.isOffline()"
        (click)="enter($event)"
      >
        {{ current() ? 'Change' : 'Enter estimate' }}
      </button>
    </div>
  `,
})
export class PlateFigureList {
  readonly modelId = input.required<string>();

  readonly revisionId = input.required<string | null>();

  readonly plate = input.required<PlateFiguresData>();

  readonly files = input.required<readonly FileRow[]>();

  readonly changed = output<void>();

  protected readonly connection = inject(Connection);

  private readonly api = inject(ApiClient);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  protected readonly isBusy = signal(false);

  protected readonly current = computed(() => {
    const set = this.plate().figures;

    return set ? figureRows(set, this.files()) : null;
  });

  protected readonly others = computed(() =>
    this.plate().beside.map((set) => figureRows(set, this.files())),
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

  protected confirm(figures: FigureRows): void {
    this.send('Figures confirmed', () =>
      this.api.post('/api/v1/imports/figures/{estimate_id}/confirm', {
        path: { estimate_id: figures.id },
        body: { outcome_key: figures.set.outcome_key, also: [] },
        idempotencyKey: randomId(),
      }),
    );
  }

  protected use(figures: FigureRows): void {
    this.send('These figures are used now', () =>
      this.api.post('/api/v1/imports/figures/{estimate_id}/use', {
        path: { estimate_id: figures.id },
        idempotencyKey: randomId(),
      }),
    );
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

  protected enter(event: Event): void {
    const plate = this.plate();

    openEstimate(
      this.surfaces,
      {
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
    this.isBusy.set(true);
    request().subscribe({
      next: () => {
        this.isBusy.set(false);
        this.toasts.success(done);
        this.changed.emit();
      },
      error: (error: unknown) => {
        const problem = ApiProblem.from(error);

        this.isBusy.set(false);
        this.toasts.error(
          problem.isConnectionProblem ? 'No answer. Check and try again.' : problem.detail,
        );
        this.changed.emit();
      },
    });
  }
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

    const grams = formatGrams(data.total.grams) ?? 'Grams unknown';
    const time = formatDuration(data.total.duration_s) ?? 'Time unknown';

    return `${data.plates.length} plates, ${grams}, ${time}`;
  });

  protected refresh(): void {
    this.data.reload();
    this.changed.emit();
  }
}
