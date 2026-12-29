/**
 * The open form in its host: title, question on top, fields, "What this does" and the buttons. The
 * drawer asks before closing with its own frame; the column and the page ask with a dialog.
 */
import { NgTemplateOutlet } from '@angular/common';
import {
  Component,
  DestroyRef,
  ElementRef,
  Injector,
  OnInit,
  afterNextRender,
  computed,
  effect,
  inject,
  input,
  output,
  runInInjectionContext,
  signal,
  untracked,
  viewChild,
} from '@angular/core';
import { firstValueFrom } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { randomId } from '../../../core/api/random-id';
import { formatTime } from '../../../core/format/instant';
import { NEVER_ARRIVED, STILL_HERE, TRY_AGAIN_STILL_HERE } from '../../../core/saves/save-rules';
import { WeighPanel } from '../../../features/filament/weigh/weigh-panel';
import { Button } from '../../ui/button/button';
import {
  SubmitFeedback,
  SubmitFeedbackDirective,
  SubmitIssue,
  SubmitSummary,
} from '../../ui/forms';
import { Icon } from '../../ui/icon/icon';
import {
  OpenSurface,
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  Surfaces,
  UnsavedChanges,
} from '../../ui/surface';
import type { LogAttemptRequest } from './api-types';
import type { FormContext, LineEntry } from './form-state';
import { confirmDiscarding } from './leave-dialog';
import { draftRequest } from './request';
import { ResultController, createResultController } from './result-controller';
import { ResultFields } from './result-fields';
import type { ResultFormHost, ResultFormOutcome, ResultSheetInput } from './result-form-types';
import { Merged, SamePrintQuestion } from './same-print-question';
import { effectSentences } from './words';

const SAVE_TITLES = {
  confirm: 'Your result isn’t saved',
  log: 'The print isn’t saved',
  change: 'Your changes aren’t saved',
} as const;

const MAIN_LABELS = {
  confirm: 'Confirm print',
  log: 'Save print',
  change: 'Save changes',
} as const;

interface MergeQuestion {
  sentence: string;

  answer: (mayDiscard: boolean) => void;

  /** "Merge them", for the focus after "Keep editing". */
  origin: HTMLElement;
}

@Component({
  selector: 'app-result-sheet',
  imports: [
    Button,
    Icon,
    NgTemplateOutlet,
    ResultFields,
    SamePrintQuestion,
    SubmitFeedbackDirective,
    SubmitSummary,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
    WeighPanel,
  ],
  templateUrl: './result-sheet.html',
  host: { class: 'contents' },
})
export class ResultSheet implements OnInit {
  readonly context = input.required<FormContext>();

  readonly host = input.required<ResultFormHost>();

  readonly startAt = input<'first-open-line' | undefined>(undefined);

  /**
   * In the log: whether the lines are of the chosen plate and times. Not while they are read again,
   * nor when that failed.
   */
  readonly factsState = input<'current' | 'loading' | 'failed'>('current');

  /** Why they didn't load. */
  readonly factsProblem = input<string | null>(null);

  readonly outcome = output<ResultFormOutcome>();

  /** The facts changed, such as after a weighing: read them again. */
  readonly reload = output<void>();

  /** What the lines of the log are asked for, also when the form opens with kept answers. */
  readonly draftChanged = output<LogAttemptRequest>();

  /** "Change what I confirmed". */
  readonly changeAsked = output<void>();

  private readonly api = inject(ApiClient);

  private readonly injector = inject(Injector);

  private readonly unsavedChanges = inject(UnsavedChanges);

  private readonly surfaces = inject(Surfaces);

  private readonly surface = inject(OpenSurface, { optional: true });

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  private readonly weighPanel = viewChild(WeighPanel);

  protected readonly controller = signal<ResultController | null>(null);

  protected readonly log = new SubmitFeedback({
    issues: () => this.logIssues(),
    rows: () => ({
      lines: this.controller()!
        .state()
        .lines.map((line) => line.state.key),
    }),
    noAnswer: () => this.controller()?.form.noAnswer() ?? false,
    checkAgain: () => this.controller()!.form.checkAgain(),
    problem: () => this.controller()?.form.problem() ?? null,
    review: () => this.reload.emit(),
    revision: () => this.controller()?.answers(),
    submit: async () => {
      await this.controller()!.save();
    },
  });

  private logIssues(): SubmitIssue[] {
    const controller = this.controller();
    const problems = controller?.problems();
    const issues: SubmitIssue[] = [];
    const add = (field: string, message?: string | null) => {
      if (message) {
        issues.push({ field, message });
      }
    };

    if (controller && problems) {
      add('name', problems.name);
      add('result', problems.result);
      add('contents', problems.parts);
      for (const which of ['started', 'ended'] as const) {
        add(which + '_at.day', problems[which]?.day);
        add(which + '_at.time', problems[which]?.time);
      }

      for (const { state } of controller.state().lines) {
        add(`lines.${state.key}.weighing`, problems.weighing[state.key]);
        add(`lines.${state.key}.grams`, problems.lines[state.key]);
      }

      if (controller.state().shown.photo) {
        add('photo', controller.photo.problem());
      }
    }

    if (this.log.attempt() && this.factsState() !== 'current') {
      issues.push({
        message:
          this.factsState() === 'loading'
            ? 'The spool details are still loading.'
            : 'The spool details didn’t load.',
        retry: () => this.reload.emit(),
      });
    }
    return issues;
  }

  /** The spool being weighed; undefined: the form shows. */
  protected readonly weighing = signal<string | null | undefined>(undefined);

  protected readonly weighWords = { save: 'Use this weight', cancel: 'Cancel' };

  constructor() {
    inject(DestroyRef).onDestroy(() => this.mergeQuestion()?.answer(false));
  }

  ngOnInit(): void {
    runInInjectionContext(this.injector, () => this.start());
  }

  private start(): void {
    const controller = createResultController({
      context: this.context,
      areFactsCurrent: computed(() => this.factsState() === 'current'),
      saved: (outcome) => this.outcome.emit(outcome),
    });

    const { initialAction, focus } = controller.input as ResultSheetInput;
    if (initialAction && !controller.form.changed()) {
      controller.answer((answers) => ({
        ...answers,
        result: initialAction === 'started' ? 'running' : initialAction,
      }));
    }

    this.controller.set(controller);
    this.followRefusals(controller);
    this.followDraft(controller);

    if (controller.input.use === 'log') {
      effect(() => {
        const problem = controller.form.problem();
        untracked(() => this.log.follow(problem));
      });
    }

    if (focus) {
      const targets = {
        name: '[data-printed-name]',
        grams: '[data-grams]',
        pieces: 'app-parts-question input, app-parts-question button',
        spool: '[data-change-spool]',
      };

      this.focusAfterDrawing(targets[focus]);
    } else if (this.startAt()) {
      this.focusFirstOpenLine(controller);
    }
  }

  /** A swap, weighing or other result came in between: the new facts show, the answers stay. */
  private followRefusals(controller: ResultController): void {
    effect(() => {
      const code = controller.form.problem()?.code;

      if (code === 'form_changed' || code === 'changed_elsewhere' || code === 'same_print_open') {
        untracked(() => this.reload.emit());
      }
    });
  }

  private followDraft(controller: ResultController): void {
    if (controller.input.use !== 'log') {
      return;
    }

    // The same draft again loads nothing.
    effect(() => {
      const draft = draftRequest(controller.input, controller.answers());

      untracked(() => this.draftChanged.emit(draft));
    });
  }

  protected readonly title = computed(() => this.controller()?.title ?? '');

  protected readonly unsaved = computed(
    () => this.weighPanel()?.unsaved() ?? this.controller()?.unsaved() ?? null,
  );

  protected readonly subtitle = computed(() => {
    const controller = this.controller()!;

    if (controller.input.use === 'log') {
      return 'For a print that Filamentry didn’t see. Only the name is required.';
    }

    const { end } = this.context().facts;
    const ended = end.ended_by
      ? `, ${end.is_seen ? 'ended' : 'ended before'} ${formatTime(end.ended_by)}`
      : '';

    return `${controller.name}${ended}`;
  });

  /** J15.12: confirmed on another device, or twice. */
  protected readonly confirmedAt = computed(() => {
    const { attempt, input } = this.context();
    const isDone =
      input.use === 'confirm' &&
      !!attempt?.confirmed_at &&
      !attempt.waiting_because &&
      attempt.owner_result !== 'unknown' &&
      attempt.settlement_complete;

    return isDone ? (formatTime(attempt!.confirmed_at) ?? '') : null;
  });

  protected readonly samePrint = computed(() => {
    const controller = this.controller()!;

    return controller.input.use === 'confirm' ? controller.context().facts.same_print : null;
  });

  protected readonly sentences = computed(() => {
    const controller = this.controller()!;
    const effect = controller.preview.effect();

    return effect ? effectSentences(effect, controller.state().result === 'unknown') : [];
  });

  /** The spool that would end up below empty, once the main button was pressed. */
  protected readonly overSpool = computed(() => {
    const controller = this.controller()!;

    if (!controller.isOverShown()) {
      return null;
    }

    const over = controller.preview.effect()?.spools.find((spool) => spool.over_by_g !== null);

    return over?.spool.label ?? null;
  });

  protected readonly mainLabel = computed(() => {
    const { input, form } = this.controller()!;

    if (input.use === 'log' && form.noAnswer()) {
      return 'Check again';
    }

    if (this.overSpool()) {
      return input.use === 'log' ? 'Do it anyway' : 'Save anyway';
    }

    return MAIN_LABELS[input.use];
  });

  /** Only a ring while the lines of the log are read again. */
  protected readonly busyText = computed(() => {
    const { input, isBusy } = this.controller()!;

    if (!isBusy()) {
      return null;
    }

    return input.use === 'confirm' ? 'Confirming' : 'Saving';
  });

  protected readonly secondLabel = computed(() => {
    const { form, input } = this.controller()!;

    if (form.noAnswer()) {
      return 'Close';
    }

    return input.use === 'confirm' ? 'Later' : 'Cancel';
  });

  protected readonly saveNote = computed(() => {
    const { form, input } = this.controller()!;

    if (form.noAnswer()) {
      return {
        tone: 'warn',
        icon: 'nolink',
        title: 'No answer. It may have worked.',
        text: 'Filamentry looks it up as soon as the server answers. Trying again can’t save it twice.',
      } as const;
    }

    const problem = form.problem();

    if (!problem) {
      return null;
    }

    const text =
      problem.code === NEVER_ARRIVED
        ? `Something went wrong. ${TRY_AGAIN_STILL_HERE}`
        : `${problem.detail} ${STILL_HERE}`;

    return { tone: 'bad', icon: 'warn', title: SAVE_TITLES[input.use], text } as const;
  });

  protected async save(): Promise<void> {
    if (this.controller()!.input.use === 'log') {
      return this.log.submit();
    }

    const result = await this.controller()!.save();

    if (result === 'mistakes') {
      this.focusAfterDrawing('[aria-invalid="true"], app-error-text');
    }
  }

  /** "Later" and "Cancel". In a drawer its frame asks first when something was typed. */
  protected async leave(): Promise<void> {
    const controller = this.controller()!;

    // Nothing closes a form that is saving.
    if (controller.isBusy()) {
      return;
    }

    if (this.host() === 'drawer') {
      this.surface?.requestClose();
      return;
    }

    if (controller.unsaved() !== null) {
      if (!(await this.unsavedChanges.confirmLeaving())) {
        return;
      }

      controller.form.discard();
    }

    if (controller.input.use !== 'confirm') {
      this.outcome.emit({ kind: 'cancelled' });
      return;
    }

    await this.fold();
    this.outcome.emit({ kind: 'later' });
  }

  /** "Later" on the Printer page folds the form on every device. */
  private async fold(): Promise<void> {
    const printId = this.context().attempt?.id;

    if (this.host() !== 'panel' || !printId) {
      return;
    }

    try {
      await firstValueFrom(
        this.api.put('/api/v1/printer/attempts/{attempt_id}/folded', {
          path: { attempt_id: printId },
          body: { is_folded: true },
          idempotencyKey: randomId(),
        }),
      );
    } catch {
      // The form closes all the same; after a reload it is open again.
    }
  }

  protected keptApart(otherId: string): void {
    this.mergeQuestion()?.answer(false);
    this.controller()!.keepApart(otherId);
    this.reload.emit();
  }

  /** The question about merging, while it stands in place of a drawer's buttons. */
  protected readonly mergeQuestion = signal<MergeQuestion | null>(null);

  /** Merging ends the form, so what was typed is let go first (D0's leave question). */
  protected readonly mayMerge = async (origin: HTMLElement): Promise<boolean> => {
    const controller = this.controller()!;

    if (controller.unsaved() === null) {
      return true;
    }

    const sentence = `Your result for ${controller.name} isn’t saved. Merging doesn’t keep it.`;

    // A drawer asks in place of its buttons; the Printer page and a phone in a surface of their own.
    return this.surface?.form() === 'drawer'
      ? this.askInButtons(this.surface, sentence, origin)
      : confirmDiscarding(this.surfaces, sentence, origin);
  };

  private askInButtons(
    surface: OpenSurface,
    sentence: string,
    origin: HTMLElement,
  ): Promise<boolean> {
    return new Promise((resolve) => {
      // Escape and Back mean Keep editing. Anything else that closes is asked by the frame.
      const stopGuarding = surface.guardClose((reason) => {
        if (reason === 'outside') {
          return false;
        }

        const isKeeping = reason === 'escape' || reason === 'back';

        this.mergeQuestion()?.answer(false);

        if (isKeeping) {
          origin.focus();
        }

        return !isKeeping;
      });
      const answer = (mayDiscard: boolean) => {
        stopGuarding();
        this.mergeQuestion.set(null);
        resolve(mayDiscard);
      };

      this.mergeQuestion.set({ sentence, answer, origin });
      this.focusAfterDrawing('[data-keep-editing]');
    });
  }

  protected keepEditing(): void {
    const question = this.mergeQuestion();

    question?.answer(false);
    question?.origin.focus();
  }

  protected showMerged({ printId, runs }: Merged): void {
    // Only now: a merge that fails leaves everything typed where it is.
    this.controller()!.form.discard();
    this.outcome.emit({ kind: 'merged', printId, runs });
  }

  /** Back from the scale, saved or not: the form is as it was, with what the weighing says. */
  protected closeWeighing(isSaved: boolean): void {
    this.weighing.set(undefined);

    if (isSaved) {
      this.reload.emit();
    }

    this.focusAfterDrawing('[data-weigh]');
  }

  /** From what the form knows: a line saved as "Don't know yet" has no field to look for. */
  private focusFirstOpenLine(controller: ResultController): void {
    afterNextRender(
      () => {
        const { lines } = controller.state();
        const place = Math.max(0, lines.findIndex(isOpenLine));
        const shown = this.element.querySelectorAll('app-filament-line')[place];

        shown?.querySelector<HTMLElement>(whatIsOpen(lines[place]))?.focus();
      },
      { injector: this.injector },
    );
  }

  private focusAfterDrawing(selector: string): void {
    afterNextRender(
      () => {
        const found = this.element.querySelector<HTMLElement>(selector);
        const field = found?.matches('app-error-text')
          ? found.closest('.field, app-filament-line')?.querySelector<HTMLElement>('input, button')
          : found;

        field?.focus();
      },
      { injector: this.injector },
    );
  }
}

/** 0 g on an unknown spool says that there was no other spool. */
function isOpenLine({ state }: LineEntry): boolean {
  const isNothing = !state.isUnknown && Number(state.grams.replace(',', '.')) === 0;

  return state.grams === '' || (state.spool === null && !isNothing);
}

/** The control that finishes the line. */
function whatIsOpen({ state }: LineEntry): string {
  if (state.isUnknown) {
    return '[data-unknown]';
  }

  return state.grams !== '' && state.spool === null ? '[data-change-spool]' : '[data-grams]';
}
