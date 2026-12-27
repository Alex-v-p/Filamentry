import {
  Component,
  ElementRef,
  Injector,
  afterNextRender,
  afterRenderEffect,
  computed,
  effect,
  inject,
  signal,
  untracked,
  viewChild,
} from '@angular/core';
import { FormField } from '@angular/forms/signals';
import { Title } from '@angular/platform-browser';
import { Router } from '@angular/router';

import { PasswordField } from '../../core/auth/password-field';
import { SIGN_IN_PATH } from '../../core/auth/return-url';
import { SessionInfo, SessionStore, StartWith } from '../../core/auth/session-store';
import { createWaitCountdown, inSeconds, waitSecondsOf } from '../../core/auth/wait-countdown';
import type { ApiProblem } from '../../core/api/problem';
import type { SaveEnd } from '../../core/saves/tracked-save';
import { Button } from '../../shared/ui/button/button';
import { Note } from '../../shared/ui/feedback/note';
import { FORM_CHECKS, FormChecks } from '../../shared/ui/forms/fields/field-base';
import { TextField } from '../../shared/ui/forms/fields/text-field';
import { Icon } from '../../shared/ui/icon/icon';
import { Toasts } from '../../shared/ui/toast/toasts';
import { GuideLink, hasGuideSection } from '../guide/guide-link';
import { DemoData } from '../settings/demo/demo-data';
import { LoadSteps } from '../settings/demo/load-steps';
import { Entrance } from './entrance';
import { ServerBlock, injectServerBlock } from './server-block';
import { createSetupAttempt } from './setup-attempt';
import { CODE_HINT, createSetupFields } from './setup-fields';
import { StartChoice } from './start-choice';

/**
 * - `form`: filling it in, also while finishing and while nobody knows whether it worked.
 * - `already`: a password is set (F6.7).
 * - `saved`: it worked, but this browser isn't signed in (F6.10).
 * - `loading`: signed in, and the demo data is loading (F6.4).
 * - `not-loaded`: signed in, but without the demo data (F6.5).
 */
type Phase = 'form' | 'already' | 'saved' | 'loading' | 'not-loaded';

/** First setup, and a new password after a reset (docs/design/D9.md, F4 to F6). */
@Component({
  selector: 'app-setup-page',
  imports: [
    Button,
    Entrance,
    FormField,
    GuideLink,
    Icon,
    LoadSteps,
    Note,
    PasswordField,
    ServerBlock,
    StartChoice,
    TextField,
  ],
  providers: [{ provide: FORM_CHECKS, useExisting: SetupPage }],
  templateUrl: './setup-page.html',
  host: { class: 'block', '(window:beforeunload)': 'askBeforeClosing($event)' },
})
export class SetupPage implements FormChecks {
  private readonly session = inject(SessionStore);

  private readonly router = inject(Router);

  private readonly toasts = inject(Toasts);

  private readonly injector = inject(Injector);

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  protected readonly block = injectServerBlock();

  protected readonly inSeconds = inSeconds;

  /** The last read of the session failed, so "Go to sign-in" leads nowhere yet. */
  protected readonly isAway = computed(() => this.session.loadError() !== null);

  protected readonly attempt = createSetupAttempt((end) => void this.finish(end));

  protected readonly wait = createWaitCountdown(() => this.button()?.nativeElement.focus());

  /** Kept from the last answer that asked for setup: a finished setup answers without it. */
  private readonly asked = signal<SessionInfo | null>(null);

  protected readonly isReset = computed(() => this.asked()?.setup_reason === 'reset');

  private readonly codeKind = computed(() => this.asked()?.setup_code_kind ?? 'log');

  protected readonly codeHint = computed(() => CODE_HINT[this.codeKind()]);

  protected readonly setup = createSetupFields(this.codeKind);

  protected readonly phase = signal<Phase>('form');

  protected readonly demo = inject(DemoData);

  /** Only a first setup is asked, never a reset. */
  protected readonly isDemoOffered = computed(() => this.asked()?.demo_offered ?? false);

  protected readonly chosenStart = signal<StartWith>('demo');

  private readonly startsWith = computed<StartWith>(() =>
    this.isDemoOffered() ? this.chosenStart() : 'empty',
  );

  /** Why it isn't saved, when that is no mistake of one field. */
  protected readonly problem = signal<string | null>(null);

  protected readonly canRestore = hasGuideSection('new-server');

  /** "Check again" is asking. */
  protected readonly isChecking = signal(false);

  readonly attempts = signal(0);

  /** While finishing, and while nobody knows the result: a second try may not differ. */
  readonly locked = computed(() => this.attempt.isPending() || this.wait.isWaiting());

  /**
   * A try of this page worked or may still. The session then says "signed in" before the result of
   * the try is known here, which is no reason to say that setup was already done.
   */
  private hasTried = false;

  private readonly codeField = viewChild(TextField);

  private readonly button = viewChild('button', { read: ElementRef<HTMLButtonElement> });

  constructor() {
    inject(Title).setTitle('Set up, Filamentry');

    afterRenderEffect(() => {
      const field = this.codeField();

      untracked(() => field?.focus());
    });

    // The form, and the focus with it, gives way to another block. Its heading says what happened.
    effect(() => {
      if (this.phase() !== 'form' && !this.block()) {
        afterNextRender(() => this.focusHeading(), { injector: this.injector });
      }
    });

    effect(() => {
      const info = this.session.session();

      if (info) {
        untracked(() => this.follow(info));
      }
    });
  }

  protected submit(event: Event): void {
    event.preventDefault();

    // Set up and signed in while the form is still here: the app's page didn't load.
    if (this.session.state() === 'signed_in') {
      void this.router.navigateByUrl('/');
      return;
    }

    if (this.locked()) {
      return;
    }

    this.attempts.update((count) => count + 1);
    this.problem.set(null);

    if (this.setup.fields().invalid()) {
      afterNextRender(() => this.focusFirstMistake(), { injector: this.injector });
      return;
    }

    const { code, password } = this.setup.values();

    this.hasTried = true;
    void this.attempt.start(code.trim(), password, this.startsWith());
  }

  /** "Try again" after the demo data didn't load. */
  protected async loadDemoAgain(): Promise<void> {
    this.phase.set('loading');
    void this.demo.load();
    await this.watchLoading();
  }

  protected async startEmpty(): Promise<void> {
    await this.router.navigateByUrl('/');
  }

  /** The server goes on when this page closes; the library then shows how far it is. */
  private async watchLoading(): Promise<void> {
    await this.demo.whenSettled();

    if (this.demo.phase() === 'loaded') {
      await this.router.navigateByUrl('/');
    } else if (this.demo.phase() === 'failed') {
      this.phase.set('not-loaded');
    }
  }

  protected async checkAgain(): Promise<void> {
    this.isChecking.set(true);
    await this.attempt.checkAgain();
    this.isChecking.set(false);
  }

  /** The guard decides by the session as it was read last, so it is read again first. */
  protected async goToSignIn(): Promise<void> {
    await this.session.load();
    await this.router.navigateByUrl(SIGN_IN_PATH);
  }

  protected askBeforeClosing(event: Event): void {
    if (this.phase() === 'form' && this.setup.isTyped()) {
      event.preventDefault();
    }
  }

  private follow(info: SessionInfo): void {
    if (info.auth_enabled === false) {
      void this.router.navigateByUrl('/');
    } else if (info.state === 'setup_required') {
      this.asked.set(info);
      this.phase.set('form');
    } else if (this.phase() === 'form' && !this.hasTried) {
      this.phase.set('already');
    }
  }

  private async finish(end: SaveEnd<SessionInfo>): Promise<void> {
    if (end.kind === 'refused') {
      this.hasTried = false;
      this.refuse(end.problem);
      return;
    }

    if (end.kind === 'closed') {
      this.hasTried = false;
      this.problem.set('It isn’t saved. Try again.');
      return;
    }

    // Only a look-up leaves this open: the browser may or may not have been signed in.
    if (this.session.state() !== 'signed_in') {
      await this.session.load();
    }

    if (this.session.state() !== 'signed_in') {
      this.phase.set('saved');
      return;
    }

    if (this.isReset()) {
      this.toasts.success('New password saved. Every other device was signed out.');
    }

    if (this.startsWith() === 'demo') {
      this.phase.set('loading');
      this.demo.follow();
      await this.watchLoading();
      return;
    }

    await this.router.navigateByUrl('/');
  }

  private refuse(problem: ApiProblem): void {
    const seconds = waitSecondsOf(problem);

    if (seconds !== null) {
      this.wait.start(seconds);
    } else if (problem.code === 'wrong_setup_code') {
      this.setup.refuseCode();
      afterNextRender(() => this.focusFirstMistake(), { injector: this.injector });
    } else if (problem.code === 'already_set_up') {
      this.phase.set('already');
      // Set up elsewhere, which this page didn't hear of.
      void this.session.load();
    } else {
      this.problem.set(problem.detail);
    }
  }

  private focusHeading(): void {
    const heading = this.element.querySelector<HTMLElement>('h1');

    if (heading) {
      // Only by script, so it gets no place in the tab order.
      heading.tabIndex = -1;
      heading.focus();
    }
  }

  private focusFirstMistake(): void {
    this.element.querySelector<HTMLElement>('input[aria-invalid="true"]')?.focus();
  }
}
