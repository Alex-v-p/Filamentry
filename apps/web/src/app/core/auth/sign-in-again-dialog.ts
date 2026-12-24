import { Component, ElementRef, afterRenderEffect, inject, viewChild } from '@angular/core';

import { GuideLink } from '../../features/guide/guide-link';
import { Button } from '../../shared/ui/button/button';
import { Note } from '../../shared/ui/feedback/note';
import { injectSurface } from '../../shared/ui/surface/open-surface';
import { SurfaceFrame, SurfaceMain, SurfaceOther } from '../../shared/ui/surface/surface-frame';
import { PasswordField } from './password-field';
import { createPasswordSignIn } from './password-sign-in';
import { SETUP_PATH } from './return-url';
import { SessionStore } from './session-store';
import type { SignInAgain } from './sign-in-again';
import { inSeconds } from './wait-countdown';

export interface SignInAgainData {
  /** What stays on the page behind it. */
  kept: string;

  /** Handed over, because that file imports this one. */
  signInAgain: SignInAgain;
}

/** Wrong tries after a lost password change, before the guide is offered: the new and the old one. */
const TRIES_WITH_BOTH = 2;

@Component({
  selector: 'app-sign-in-again',
  imports: [Button, GuideLink, Note, PasswordField, SurfaceFrame, SurfaceMain, SurfaceOther],
  // On a phone a sheet has a cross of its own, which would do nothing here.
  host: { class: 'block [&_[aria-label=Close]]:hidden' },
  template: `
    <form novalidate (submit)="submit($event)">
      <app-surface-frame>
        <div class="col g16">
          @if (signInAgain.mayHaveChangedPassword()) {
            <p>Your session ended.</p>

            <p>
              Your password may have been changed just now. Try the new one first, then the old one.
            </p>
          } @else {
            <p>Your session ended. {{ surface.data.kept }}</p>
          }

          @if (session.unansweredSignIn()) {
            <app-note
              kind="bad"
              icon="nolink"
              heading="Filamentry isn’t answering"
              body="What you typed is still here. Try again in a moment."
            />
          }

          @if (login.wait.isWaiting()) {
            <app-note
              kind="warn"
              icon="clock"
              [heading]="'Wait ' + inSeconds(login.wait.secondsLeft())"
              [quiet]="true"
              body="Too many wrong passwords. Devices that are already signed in stay signed in."
            />
          }

          <app-password-field
            label="Password"
            [value]="login.password()"
            (valueChange)="login.type($event)"
            [mistake]="login.mistake()"
            [disabled]="login.busy() || login.wait.isWaiting()"
          />

          @if (signInAgain.mayHaveChangedPassword() && login.wrongTries() >= triesWithBoth) {
            <p class="s m">
              Forgot it? The <app-guide-link section="reset">setup guide</app-guide-link> shows how
              to reset the password.
            </p>
          }
        </div>

        <button
          #button
          surfaceMain
          appButton
          type="submit"
          kind="primary"
          [busy]="login.busy()"
          busyText="Signing in"
          [unavailable]="login.wait.isWaiting()"
        >
          @if (login.wait.isWaiting()) {
            <!-- A name that changes every second would be read out every second. -->
            <span aria-hidden="true">Try again in {{ login.wait.secondsLeft() }} s</span>
            <span class="sr-only">Sign in</span>
          } @else {
            Sign in
          }
        </button>

        <button surfaceOther type="button" class="btn quiet" (click)="leave()">
          Leave without saving
        </button>
      </app-surface-frame>
    </form>
  `,
})
export class SignInAgainDialog {
  protected readonly surface = injectSurface<SignInAgainData>();

  protected readonly signInAgain = this.surface.data.signInAgain;

  protected readonly triesWithBoth = TRIES_WITH_BOTH;

  protected readonly inSeconds = inSeconds;

  protected readonly session = inject(SessionStore);

  private readonly field = viewChild(PasswordField);

  private readonly button = viewChild('button', { read: ElementRef<HTMLButtonElement> });

  protected readonly login = createPasswordSignIn({
    field: () => this.field(),
    waitIsOver: () => this.button()?.nativeElement.focus(),
  });

  constructor() {
    // The surface focuses its first field, which is this one; this also covers a slow render.
    afterRenderEffect(() => this.field()?.focus());
  }

  protected async submit(event: Event): Promise<void> {
    event.preventDefault();

    // A reset on the server left no password to sign in with.
    if (this.session.state() !== 'setup_required') {
      await this.login.submit();
    }

    if (this.session.state() === 'setup_required') {
      await this.signInAgain.leave(SETUP_PATH);
    }
  }

  protected leave(): void {
    void this.signInAgain.leave();
  }
}
