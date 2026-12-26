import { inject, signal } from '@angular/core';

import { ApiProblem } from '../api/problem';
import type { PasswordField } from './password-field';
import { SessionStore } from './session-store';
import { createWaitCountdown, waitSecondsOf } from './wait-countdown';

/**
 * One try to sign in with a password, for the sign-in page and the "Sign in again" dialog. What
 * follows a success is up to whoever follows the session. Call in an injection context.
 */
export function createPasswordSignIn(options: {
  field: () => PasswordField | undefined;
  waitIsOver: () => void;
}) {
  const session = inject(SessionStore);
  const password = signal('');
  const mistake = signal<string | null>(null);
  const busy = signal(false);
  const wrongTries = signal(0);
  const wait = createWaitCountdown(options.waitIsOver);

  async function refuse(problem: ApiProblem): Promise<void> {
    const seconds = waitSecondsOf(problem);

    if (seconds !== null) {
      wait.start(seconds);
      return;
    }

    if (problem.code === 'wrong_password') {
      wrongTries.update((count) => count + 1);
      mistake.set('That password isn’t right. Try again.');
      options.field()?.select();
      return;
    }

    // Nothing says that the password was wrong. The page and the dialog say what is the matter.
    if (problem.isConnectionProblem || problem.status === 503) {
      session.waitForServer(problem);
      return;
    }

    // Such as a reset meanwhile: the state says where to go. The dialog reads it right after this
    // try, so the try isn't over before the state is in.
    if (problem.code === 'setup_required') {
      await session.load();
    }

    mistake.set(problem.detail);
  }

  return {
    password,
    mistake: mistake.asReadonly(),
    busy: busy.asReadonly(),
    wrongTries: wrongTries.asReadonly(),
    wait,

    type(value: string): void {
      password.set(value);
      mistake.set(null);
    },

    async submit(): Promise<void> {
      if (busy() || wait.isWaiting()) {
        return;
      }

      if (!password()) {
        mistake.set('Type your password first.');
        options.field()?.focus();
        return;
      }

      mistake.set(null);
      busy.set(true);

      try {
        await session.signIn(password());
      } catch (error) {
        await refuse(ApiProblem.from(error));
      }

      busy.set(false);
    },
  };
}
