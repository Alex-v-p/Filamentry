import { _IdGenerator } from '@angular/cdk/a11y';
import { NgTemplateOutlet } from '@angular/common';
import {
  Component,
  DestroyRef,
  Directive,
  ElementRef,
  Injector,
  afterNextRender,
  booleanAttribute,
  computed,
  contentChild,
  inject,
  input,
  output,
  signal,
} from '@angular/core';

import { Button } from '../button/button';
import { Icon } from '../icon/icon';
import { isField } from './first-focus';
import { BODY, BOX, BUTTONS, STACKED_BUTTONS } from './surface-frame-classes';
import { OpenSurface } from './open-surface';
import { dragSheetDown } from './sheet-drag';
import { SurfaceForm } from './surface-types';
import type { SurfaceStepState } from './surface-step';
import {
  ExtraChoice,
  LeaveQuestion,
  UnsavedWorks,
  runExtraChoice,
  sentenceOf,
} from './unsaved-works';

/** The main button of a surface. The frame puts it where the form of the surface wants it. */
@Directive({ selector: '[surfaceMain]' })
export class SurfaceMain {}

/** Every other button of a surface: Cancel, Clear, Keep. */
@Directive({ selector: '[surfaceOther]' })
export class SurfaceOther {}

/** What went wrong, above the buttons. Everything typed stays. */
export interface SurfaceProblem {
  title: string;
  text?: string;
  /** Whether the server said no (red, the default), or didn't answer at all (amber). */
  tone?: 'refused' | 'no-answer';
}

/** What the question is about: everything in the surface, or only its open step. */
type AskingAbout = 'surface' | 'step';

/**
 * The box around the content of a surface: title, body and buttons in the order that belongs to
 * its form (docs/design/D0.md, boards P2 to P5). Content components put themselves in here:
 *
 *     <app-surface-frame [problem]="problem()" [unsaved]="unsaved()">
 *       …fields…
 *       <button surfaceMain class="btn pri" type="submit">Save weight</button>
 *       <button surfaceOther class="btn" type="button" (click)="surface.requestClose()">Cancel</button>
 *     </app-surface-frame>
 */
@Component({
  selector: 'app-surface-frame',
  imports: [Button, Icon, NgTemplateOutlet],
  templateUrl: './surface-frame.html',
  host: { class: 'flex min-h-0 w-full flex-col', '[class.h-full]': 'isFullHeight()' },
})
export class SurfaceFrame {
  readonly problem = input<SurfaceProblem | null>(null);

  /** Takes the place of the surface's title in view, such as a menu's sheet on a phone. */
  readonly heading = input<string | null>(null);

  /**
   * "You haven't saved this weight." while there are changes, else null. Closing or leaving the
   * page then asks first: a drawer in place of its buttons, anything smaller in place of its
   * content, a drawer on a phone in a sheet. A form made with `createEditForm` brings its own
   * sentence, so it only needs this to say something else.
   */
  readonly unsaved = input<string | null>(null);

  /** A third button on that question, such as "Save figures". */
  readonly extraChoice = input<ExtraChoice | null>(null);

  /** Popovers about one thing start with the main button (P2.5). */
  readonly mainFirst = input(false, { transform: booleanAttribute });

  /** Let long forms scroll independently of their actions on a phone. */
  readonly keepPageActionsVisible = input(false);

  /** On a phone the focus starts on the title, so that filters don't open the keyboard. */
  readonly titleFirst = input(false, { transform: booleanAttribute });

  /** The content says by itself what it is, such as a calendar. A sheet still shows the title. */
  readonly hidesTitle = input(false, { transform: booleanAttribute });

  /** A dialog with the cross that a drawer and a sheet have anyway. */
  readonly hasCross = input(false, { transform: booleanAttribute });

  readonly discarded = output<void>();

  protected readonly surface = inject(OpenSurface);

  protected readonly titleId = inject(_IdGenerator).getId('surface-title-');

  protected readonly form = this.surface.form;

  protected readonly isAsking = this.surface.asking;

  protected readonly questionId = inject(_IdGenerator).getId('surface-question-');

  protected readonly askingAbout = signal<AskingAbout>('surface');

  /** The third button's work is under way: it can't be started again. */
  protected readonly isExtraRunning = signal(false);

  /**
   * While that work is under way nothing on the question answers and nothing can be typed. A
   * surface stops counting as saving after 15 s without an answer, and then lets go again.
   */
  protected readonly isLocked = computed(() => this.isExtraRunning() && this.surface.saving());

  /** Tells one question from the next, for an answer that comes late. */
  private questionNumber = 0;

  /** Everything but a drawer asks in place of its content, which stays alive behind it. */
  protected readonly replacesContent = computed(
    () => this.isAsking() && !['drawer', 'page'].includes(this.form()),
  );

  /** A drawer on a phone is a full page, and asks in a sheet over it. */
  protected readonly asksInSheet = computed(() => this.isAsking() && this.form() === 'page');

  /** The main answer comes first where the main button does, and on any sheet. */
  protected readonly isKeepFirst = computed(() =>
    ['drawer', 'page', 'sheet'].includes(this.form()),
  );

  protected readonly titleText = computed(
    () => this.surface.step()?.title ?? this.heading() ?? this.surface.title,
  );

  protected readonly boxClass = computed(() => BOX[this.form()]);

  private readonly pinned = computed(() => this.form() === 'page' && this.keepPageActionsVisible());

  protected readonly bodyClass = computed(() =>
    this.pinned() ? BODY.page + ' min-h-0 flex-1 overflow-y-auto' : BODY[this.form()],
  );

  protected readonly isFullHeight = computed(() => ['drawer', 'page'].includes(this.form()));

  /** On a phone the buttons of a dialog stand under each other. */
  protected readonly isStacked = computed(
    () => this.surface.kind === 'dialog' && this.form() === 'sheet',
  );

  protected readonly buttonsClass = computed(() => {
    if (this.pinned()) return BUTTONS.page + ' shrink-0 pt-2';

    const isStackedQuestion = this.isAsking() && this.form() === 'sheet';

    return this.isStacked() || isStackedQuestion ? STACKED_BUTTONS : BUTTONS[this.form()];
  });

  protected readonly stackedClass = STACKED_BUTTONS;

  protected readonly isMainFirst = computed(
    () => this.mainFirst() || this.isStacked() || this.isFullHeight(),
  );

  protected readonly isMainWide = computed(
    () => this.isFullHeight() || (this.form() === 'sheet' && !this.mainFirst()),
  );

  /** Menus and pick lists are named by their own list. */
  protected readonly isDialog = computed(() => !['menu', 'list'].includes(this.form()));

  protected readonly isTitleHidden = computed(() => this.hidesTitle() && this.form() === 'popover');

  protected readonly hasCloseButton = computed(
    () => this.hasCross() || ['drawer', 'sheet'].includes(this.form()),
  );

  /** A full page leaves the phone tabs usable, so it isn't modal for a screen reader. */
  protected readonly isModal = computed(() => this.surface.isModal() && this.form() !== 'page');

  protected readonly titleClass = computed(() => {
    const classes: Partial<Record<SurfaceForm, string>> = { drawer: 't1', popover: 't3' };

    return classes[this.form()] ?? 't2';
  });

  /** The question whether to discard takes the place of the note too. */
  protected readonly shownProblem = computed(() => (this.isAsking() ? null : this.problem()));

  /** In a popover the title and the text are one line. */
  protected readonly problemLine = computed(() => {
    const { title, text = '' } = this.shownProblem() ?? { title: '' };
    const sentence = title.endsWith('.') ? title : `${title}.`;

    return `${sentence} ${text}`.trim();
  });

  protected readonly hasButtons = computed(
    () => !!this.main() || !!this.other() || this.isAsking() || !!this.shownProblem(),
  );

  /** Not a computed: which forms there are is no signal. */
  protected questionSentence(): string | null {
    return this.askingAbout() === 'step'
      ? (this.surface.step()?.sentence() ?? null)
      : this.unsavedSentence();
  }

  private readonly main = contentChild(SurfaceMain, { descendants: true });

  private readonly other = contentChild(SurfaceOther, { descendants: true });

  private readonly injector = inject(Injector);

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  private readonly works = inject(UnsavedWorks);

  private lastField: HTMLElement | null = null;

  /** For a navigation that waits for the answer to the question. */
  private answerLeaving: ((mayLeave: boolean) => void) | null = null;

  constructor() {
    const stopGuarding = this.surface.guardClose((reason) => {
      if (this.isAsking()) {
        // Escape on the question means Keep editing; a click elsewhere leaves it standing.
        if (reason !== 'outside' && reason !== 'replaced') {
          this.keepEditing();
        }

        return false;
      }

      const step = this.surface.step();

      // Escape and Back go one step back; X, Cancel and a click outside close everything.
      if (step && (reason === 'escape' || reason === 'back')) {
        this.leaveStep(step);
        return false;
      }

      if (this.unsavedSentence() === null) {
        return true;
      }

      this.ask('surface');
      return false;
    });
    const unregister = this.works.register({
      surface: this.surface,
      sentence: () => this.unsavedSentence(),
      lastField: () => this.lastField,
      ask: () => this.askBeforeLeaving(),
    });
    const stopDragging = dragSheetDown(this.element, {
      isSheet: () => this.form() === 'sheet',
      close: () => this.surface.requestClose('cancel'),
    });

    inject(DestroyRef).onDestroy(() => {
      stopGuarding();
      stopDragging();
      unregister();

      // Closed in another way, such as by a save that succeeded: nothing is left to lose.
      this.settleLeaving(true);
      this.isAsking.set(false);
      this.surface.answered(false);
    });
  }

  /** Not a computed: which forms there are is no signal. */
  protected unsavedSentence(): string | null {
    const own = this.unsaved() ?? sentenceOf(this.works.changedInside(this.surface));
    const step = this.surface.step()?.sentence() ?? null;
    const sentences = [own, step].filter((sentence) => sentence !== null);

    return sentences.length ? sentences.join(' ') : null;
  }

  protected rememberField(event: FocusEvent): void {
    if (event.target instanceof HTMLElement && isField(event.target)) {
      this.lastField = event.target;
    }
  }

  /** In a drawer the fields stay in view, and typing in one means Keep editing. */
  protected keepEditingByTyping(): void {
    if (this.isAsking() && this.form() === 'drawer' && !this.isLocked()) {
      this.stopAsking();
    }
  }

  protected keepEditing(): void {
    if (this.isLocked()) {
      return;
    }

    const focusField = () => {
      const field =
        this.lastField ??
        [...this.element.querySelectorAll<HTMLElement>('input, select, textarea')].find(isField);

      field?.focus();
    };

    this.stopAsking();

    // Hidden or inert content can only take the focus after it is drawn again.
    afterNextRender(focusField, { injector: this.injector });
  }

  protected discard(): void {
    if (this.isLocked()) {
      return;
    }

    if (this.askingAbout() === 'step') {
      const step = this.surface.step();

      this.stopAsking();
      step?.discard();
      step?.close();
      return;
    }

    this.works.changedInside(this.surface).forEach((work) => work.discard?.());
    this.surface.step()?.discard();
    this.discarded.emit();
    this.leave();
  }

  protected async chooseExtra(choice: ExtraChoice): Promise<void> {
    if (this.isExtraRunning()) {
      return;
    }

    const question = this.questionNumber;

    this.isExtraRunning.set(true);
    this.surface.setSaving(true);

    const mayLeave = await runExtraChoice(choice);

    this.isExtraRunning.set(false);
    this.surface.setSaving(false);

    // After 15 s the owner can move on; a late answer then closes nothing.
    if (!this.isAsking() || question !== this.questionNumber) {
      return;
    }

    if (mayLeave) {
      this.leave();
    } else {
      this.keepEditing();
    }
  }

  private stopAsking(): void {
    this.isAsking.set(false);
    this.settleLeaving(false);
    this.surface.answered(false);
  }

  /** The changes are let go, so the surface closes. */
  private leave(): void {
    this.isAsking.set(false);
    this.settleLeaving(true);
    // Before closing, which takes the frame away.
    this.surface.answered(true);
    this.surface.close();
  }

  private leaveStep(step: SurfaceStepState): void {
    if (step.sentence() === null) {
      step.close();
    } else {
      this.ask('step');
    }
  }

  private askBeforeLeaving(): LeaveQuestion {
    // Nothing closes a surface that is saving, so a link doesn't either.
    const answer = this.surface.saving()
      ? Promise.resolve(false)
      : new Promise<boolean>((resolve) => {
          this.settleLeaving(false);
          this.answerLeaving = resolve;
          this.ask('surface');
        });

    return { answer, isOpen: this.isAsking, keepEditing: () => this.keepEditing() };
  }

  private settleLeaving(mayLeave: boolean): void {
    this.answerLeaving?.(mayLeave);
    this.answerLeaving = null;
  }

  private ask(about: AskingAbout): void {
    this.questionNumber += 1;
    this.askingAbout.set(about);
    this.isAsking.set(true);

    afterNextRender(() => this.element.querySelector<HTMLElement>('[data-surface-keep]')?.focus(), {
      injector: this.injector,
    });
  }
}
