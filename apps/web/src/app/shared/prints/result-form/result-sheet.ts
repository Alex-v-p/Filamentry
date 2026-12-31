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
import type { Choice } from './answers';
import type { LogAttemptRequest } from './api-types';
import { formState, type FormContext, type LineEntry } from './form-state';
import { confirmDiscarding } from './leave-dialog';
import { draftRequest } from './request';
import { ResultController, createResultController } from './result-controller';
import { ResultFields } from './result-fields';
import type { ResultFormHost, ResultFormOutcome, ResultSheetInput } from './result-form-types';
import { Merged, SamePrintQuestion } from './same-print-question';
import { effectSentences, overSentence } from './words';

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
  readonly editing = output<void>();

  /** The facts changed, such as after a weighing: read them again. */
  readonly reload = output<void>();

  /** What the lines of the log are asked for, also when the form opens with kept answers. */
  readonly draftChanged = output<LogAttemptRequest>();

  /** "Change what I confirmed". */
  readonly changeAsked = output<import('./answers').Answers>();
  readonly previousAnswers = input<import('./answers').Answers>();

  private readonly api = inject(ApiClient);

  private readonly injector = inject(Injector);

  private readonly unsavedChanges = inject(UnsavedChanges);

  private readonly surfaces = inject(Surfaces);

  protected async reviewSwap(event: MouseEvent): Promise<void> {
    const origin = event.currentTarget as HTMLElement;
    const id = this.context().attempt?.id;
    const { openSlotReviews } = await import('../../../features/filament/slots/slot-reviews');
    if (id && origin.isConnected) openSlotReviews(this.surfaces, origin, id);
  }

  private readonly surface = inject(OpenSurface, { optional: true });

  protected readonly pinSave = computed(() => {
    const { input } = this.context();
    return this.surface?.form() === 'page' && input.use === 'log' && !!input.about?.modelId;
  });

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  private readonly weighPanel = viewChild(WeighPanel);

  // Switching to Started asks for a fresh draft. Submit once that draft arrives.
  protected readonly countConflict = signal('');
  private readonly fields = viewChild(ResultFields);
  protected readonly requestedStart = signal<string | null>(null);

  protected readonly controller = signal<ResultController | null>(null);

  protected readonly log = new SubmitFeedback({
    issues: () => this.logIssues(),
    validate: () =>
      this.countConflict() ? [{ field: 'result', message: this.countConflict() }] : [],
    rows: () => ({
      contents: this.controller()!
        .state()
        .parts.map((part) => part.line.revision_id),
      lines: this.controller()!
        .state()
        .lines.map((line) => line.state.lineId ?? line.state.key),
    }),
    noAnswer: () => this.controller()?.form.noAnswer() ?? false,
    checkAgain: () => this.controller()!.form.checkAgain(),
    problem: () => this.controller()?.form.problem() ?? null,
    review: () => this.reload.emit(),
    revision: () => this.controller()?.answers(),
    unchanged: () => {
      const current = this.controller();
      return current?.input.use === 'change' && !current.form.changed();
    },
    finish: () => this.outcome.emit({ kind: 'cancelled' }),
    submit: async (tokens) => {
      const controller = this.controller()!;
      if (controller.state().result === 'running' && !(await this.canRecordStart(controller)))
        return;
      await controller.save(tokens);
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
      add('kept', problems.kept);
      add('result', problems.result);
      if (problems.parts) {
        for (const { line, good } of controller.state().parts) {
          if (good !== null && (!Number.isInteger(good) || good < 0 || good > line.copies)) {
            add(
              'contents.' + line.revision_id + '.good',
              'Enter 0 to ' + line.copies + ' good pieces, or leave it blank.',
            );
          }
        }
      }

      for (const which of ['started', 'ended'] as const) {
        add(which + '_at.day', problems[which]?.day);
        add(which + '_at.time', problems[which]?.time);
      }

      for (const { state } of controller.state().lines) {
        add(`lines.${state.lineId ?? state.key}.weighing`, problems.weighing[state.key]);
        add(`lines.${state.lineId ?? state.key}.grams`, problems.lines[state.key]);
      }

      if (controller.state().shown.photo) {
        add('photo', controller.photo.problem());
      }
    }

    if (this.log.attempt() && this.factsState() !== 'current') {
      issues.push({
        message:
          this.factsState() === 'loading'
            ? 'The plate and spool details are still loading.'
            : (this.factsProblem() ?? 'The print details didn’t load.'),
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

    const previous = this.previousAnswers();
    if (previous) controller.answer(() => previous);
    const { initialAction, focus } = controller.input as ResultSheetInput;
    if (initialAction && !previous && !controller.form.changed()) {
      controller.restoreShortcut(initialAction === 'started' ? 'running' : initialAction);
    }

    this.controller.set(controller);
    if (this.host() === 'panel') {
      effect(() => {
        if (
          controller.form.changed() ||
          controller.isBusy() ||
          controller.form.noAnswer() ||
          controller.photo.isUploading() ||
          controller.photo.failed() ||
          this.weighing() !== undefined
        ) {
          untracked(() => this.editing.emit());
        }
      });
    }
    this.followRefusals(controller);
    this.followDraft(controller);
    effect(() => {
      const requested = this.requestedStart();
      if (!requested) {
        return;
      }

      if (
        this.factsState() === 'failed' ||
        (requested !== JSON.stringify(controller.answers()) &&
          controller.state().result !== 'running')
      ) {
        this.requestedStart.set(null);
        return;
      }
      if (this.fields()?.printed()?.pickingOnlyPlate()) return;
      const draft = draftRequest(controller.input, controller.answers());
      if (
        this.factsState() === 'current' &&
        JSON.stringify(this.context().draft) === JSON.stringify(draft)
      ) {
        this.requestedStart.set(null);
        untracked(() => void this.log.submit());
      }
    });

    effect(() => {
      const problem = controller.form.problem();
      untracked(() => this.log.follow(problem));
    });

    if (focus) {
      const targets = {
        name: '[data-printed-name]',
        grams: '[data-grams]',
        pieces: 'app-parts-question input, app-parts-question .seg button',
        spool: '[data-change-spool]',
      };

      const line = (controller.input as ResultSheetInput & { focusLine?: number }).focusLine;
      this.focusAfterDrawing(targets[focus], line);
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
      return 'Blank means unknown. Change any estimate before saving.';
    }

    const attempt = this.context().attempt;
    if (attempt?.state === 'running' && attempt.origin === 'observed') {
      return 'The printer still reports printing. Your result will wait for review.';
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
  protected readonly discrepancies = computed(() =>
    this.overSpool()
      ? (this.controller()!
          .preview.effect()
          ?.spools.filter((s) => s.over_by_g != null)
          .map(overSentence) ?? [])
      : [],
  );
  protected readonly overSpool = computed(() => {
    const controller = this.controller()!;

    if (!controller.isOverShown()) {
      return null;
    }

    const over = controller.preview.effect()?.spools.find((spool) => spool.over_by_g !== null);

    return over?.spool.label ?? null;
  });

  protected readonly mainLabel = computed(() => {
    const controller = this.controller()!;
    if (controller.form.noAnswer()) {
      return 'Check again';
    }
    if (this.overSpool()) {
      return 'Do it anyway';
    }
    if (controller.input.use === 'change') {
      return 'Save change';
    }

    return this.actionLabel(controller.state().result ?? 'unknown');
  });

  protected actionLabel(choice: Choice): string {
    const controller = this.controller()!;
    if (choice === 'running') {
      return 'Started';
    }
    if (choice === 'unknown') {
      return 'Save with result open';
    }
    if (choice === 'partly_good') {
      return 'Save as partly good';
    }
    if (choice === 'cancelled') {
      return 'Save as cancelled';
    }
    if (controller.input.use === 'log') {
      return choice === 'good' ? 'Save as good' : 'Save failure';
    }

    const answers = controller.answers();
    const state = formState(controller.context(), { ...answers, result: choice });
    const [line] = state.lines;
    const label = choice === 'good' ? 'Confirm good' : 'Confirm failed';
    if (state.lines.length !== 1 || line.state.isAfterOnly) {
      return label;
    }

    const mark = line.state.isSlicerValue ? '≈' : '';
    const amount = line.state.grams;
    return label + ' · ' + (amount ? mark + amount + ' g' : 'grams unknown');
  }

  protected readonly otherActions = computed(() => {
    const controller = this.controller()!;
    if (
      controller.input.use === 'change' ||
      controller.isLocked() ||
      controller.form.noAnswer() ||
      this.overSpool()
    ) {
      return [];
    }
    const selected = controller.state().result ?? 'unknown';
    const choices: Choice[] = ['good', 'failed', 'unknown'];
    return choices.filter((choice) => choice !== selected);
  });

  protected async choose(choice: Choice): Promise<void> {
    const controller = this.controller()!;
    if (controller.isLocked() || this.log.busy()) {
      return;
    }
    if (choice === 'running' && !(await this.canRecordStart(controller))) {
      return;
    }
    this.countConflict.set('');
    if (choice !== 'running' && controller.allProblems().parts) {
      await this.log.submit();
      return;
    }
    const conflicts = controller.state().parts.some(({ line, good }) => {
      const answer = controller.answers().parts[line.revision_id];
      return (
        answer &&
        answer.good !== undefined &&
        choice !== 'partly_good' &&
        good !== (choice === 'good' ? line.copies : choice === 'unknown' ? null : 0)
      );
    });
    if (conflicts && choice !== 'running') {
      this.countConflict.set(
        'This result would replace your piece counts. Check the counts or save as partly good.',
      );
      await this.log.submit();
      return;
    }
    controller.chooseResult(choice);
    if (
      controller.input.use === 'log' &&
      (choice === 'running' || this.context().draft?.status === 'started')
    ) {
      this.requestedStart.set(JSON.stringify(controller.answers()));
      return;
    }
    await this.log.submit();
  }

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

  private async canRecordStart(controller: ResultController): Promise<boolean> {
    const answers = controller.answers();
    const dropped: string[] = [];
    if (
      answers.kept?.length ||
      [...Object.values(answers.lines), ...answers.added].some(
        (line) => line.amount?.grams?.trim() || line.weighed,
      )
    ) {
      dropped.push('grams');
    }
    if (answers.photo || controller.photo.isUploading() || controller.photo.failed()) {
      dropped.push('photo');
    }
    if (answers.ended?.day || answers.ended?.time || answers.ended?.isUnreadable) {
      dropped.push('end time');
    }
    if (
      Object.values(answers.parts).some(
        (part) => part.typed !== undefined || part.fit !== undefined || part.good != null,
      )
    ) {
      dropped.push('piece counts or fit');
    }
    if (!dropped.length) {
      return true;
    }

    const discard = await confirmDiscarding(
      this.surfaces,
      'Recording a start will discard your ' + dropped.join(', ') + '.',
      this.element.querySelector<HTMLElement>('[data-result-save]')!,
      'Record the start without these details?',
      'Discard and record start',
    );
    if (!discard || controller.isLocked()) {
      return false;
    }
    controller.photo.remove();
    controller.photo.clearFailure();
    controller.answer((current) => ({
      ...current,
      ended: undefined,
      parts: {},
      kept: [],
      lines: Object.fromEntries(
        Object.entries(current.lines).map(([key, line]) => [
          key,
          { ...line, amount: undefined, weighed: undefined },
        ]),
      ),
      added: current.added.map((line) => ({ ...line, amount: undefined, weighed: undefined })),
    }));
    return true;
  }

  protected async save(): Promise<void> {
    this.countConflict.set('');
    const controller = this.controller()!;
    if (controller.state().result === 'running' && !(await this.canRecordStart(controller))) {
      return;
    }
    await this.log.submit();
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
  protected async closeWeighing(isSaved: boolean): Promise<void> {
    if (!isSaved && this.weighPanel()?.unsaved() && !(await this.unsavedChanges.confirmLeaving()))
      return;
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

  private focusAfterDrawing(selector: string, index = 0): void {
    afterNextRender(
      () => {
        const found = this.element.querySelectorAll<HTMLElement>(selector)[index];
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
  return state.grams !== '' && state.spool === null ? '[data-change-spool]' : '[data-grams]';
}
