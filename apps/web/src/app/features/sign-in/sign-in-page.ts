import {
  Component,
  ElementRef,
  afterRenderEffect,
  computed,
  effect,
  inject,
  input,
  untracked,
  viewChild,
} from '@angular/core';
import { Title } from '@angular/platform-browser';
import { Router } from '@angular/router';

import { PasswordField } from '../../core/auth/password-field';
import { createPasswordSignIn } from '../../core/auth/password-sign-in';
import { SETUP_PATH, safeReturnUrl } from '../../core/auth/return-url';
import { SessionStore } from '../../core/auth/session-store';
import { inSeconds } from '../../core/auth/wait-countdown';
import { DISPLAY_TIME_ZONE, formatTime, parseInstant } from '../../core/format/instant';
import { Button } from '../../shared/ui/button/button';
import { Note, NoteKind } from '../../shared/ui/feedback/note';
import { IconName } from '../../shared/ui/icon/icons';
import { GuideLink } from '../guide/guide-link';
import { Entrance } from './entrance';
import { ServerBlock, injectServerBlock } from './server-block';

/** The one message above the form: what happened, so that the owner knows what to do. */
interface Message {
  kind: NoteKind;

  icon: IconName;

  heading: string;

  isCountingDown?: boolean;

  body: string;
}

const DAY_AND_MONTH = new Intl.DateTimeFormat('en-GB', {
  timeZone: DISPLAY_TIME_ZONE,
  day: 'numeric',
  month: 'long',
});

/** Sign-in (docs/design/D9.md, F1 to F3). */
@Component({
  selector: 'app-sign-in-page',
  imports: [Button, Entrance, GuideLink, Note, PasswordField, ServerBlock],
  templateUrl: './sign-in-page.html',
  host: { class: 'block' },
})
export class SignInPage {
  /** From the address: where to go after signing in. */
  readonly returnTo = input<string>();

  private readonly session = inject(SessionStore);

  private readonly router = inject(Router);

  private readonly field = viewChild(PasswordField);

  private readonly button = viewChild('button', { read: ElementRef<HTMLButtonElement> });

  protected readonly block = injectServerBlock();

  protected readonly login = createPasswordSignIn({
    field: () => this.field(),
    waitIsOver: () => this.button()?.nativeElement.focus(),
  });

  protected readonly message = computed<Message | null>(() => {
    if (this.login.wait.isWaiting()) {
      return {
        kind: 'warn',
        icon: 'clock',
        heading: `Wait ${inSeconds(this.login.wait.secondsLeft())}`,
        isCountingDown: true,
        body: 'Too many wrong passwords. Devices that are already signed in stay signed in.',
      };
    }

    return this.restoredMessage() ?? this.endedMessage();
  });

  constructor() {
    inject(Title).setTitle('Sign in, Filamentry');

    // The field appears once the server said that signing in can work.
    afterRenderEffect(() => {
      const field = this.field();

      untracked(() => field?.focus());
    });

    // Also a sign-in or a reset elsewhere, and the first answer of a server that was away.
    effect(() => {
      const state = this.session.state();

      if (state === 'signed_in') {
        untracked(() => this.openApp());
      } else if (state === 'setup_required') {
        void this.router.navigateByUrl(SETUP_PATH);
      }
    });
  }

  protected submit(event: Event): void {
    event.preventDefault();

    // Signed in while this page is still here: the app's page didn't load. Pressing tries it again.
    if (this.session.state() === 'signed_in') {
      this.openApp();
      return;
    }

    void this.login.submit();
  }

  private openApp(): void {
    void this.router.navigateByUrl(safeReturnUrl(this.returnTo()));
  }

  private restoredMessage(): Message | null {
    const restored = this.session.session()?.restored_from;
    const instant = parseInstant(restored);

    if (instant === null) {
      return null;
    }

    const backup = `${DAY_AND_MONTH.format(instant)}, ${formatTime(restored)}`;

    return {
      kind: 'info',
      icon: 'history',
      heading: 'Filamentry was restored',
      body: `This is the backup of ${backup}. Use the password you had then. Every device was signed out.`,
    };
  }

  private endedMessage(): Message | null {
    const ending = this.session.endedHow();

    if (ending === null) {
      return null;
    }

    if (ending !== 'ended') {
      return {
        kind: 'ok',
        icon: 'check',
        heading: 'You’re signed out',
        body:
          ending === 'signed_out'
            ? 'Your other devices stay signed in.'
            : 'Every device was signed out.',
      };
    }

    const search = this.router.parseUrl(safeReturnUrl(this.returnTo())).queryParams['q'];
    const place = search ? `your search for “${search}”` : 'the page you were on';

    return {
      kind: 'info',
      icon: 'info',
      heading: 'You were signed out',
      body: `Sign in and you go back to ${place}.`,
    };
  }
}
