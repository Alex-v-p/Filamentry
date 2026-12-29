import { inject, signal } from '@angular/core';

import { SubmitFeedback } from '../../shared/ui/forms';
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
  openApp?: () => void;
  resetRequired?: () => void | Promise<void>;
}) {
  const session = inject(SessionStore);
  const password = signal('');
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
      feedback.refuse(
        new ApiProblem({
          kind: problem.kind,
          status: problem.status,
          code: problem.code,
          detail: problem.detail,
          fieldErrors: [{ field: 'password', message: 'That password isn’t right. Try again.' }],
        }),
      );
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

    feedback.refuse(problem);
  }

  const feedback = new SubmitFeedback({
    validate: () => {
      if (wait.isWaiting()) {
        return [{ message: 'Wait for the countdown, then try again.' }];
      }
      if (session.state() === 'signed_in' || session.state() === 'setup_required' || password()) {
        return [];
      }
      return [{ field: 'password', message: 'Type your password first.' }];
    },
    submit: async () => {
      if (session.state() === 'signed_in') {
        options.openApp?.();
        return;
      }

      if (session.state() !== 'setup_required') {
        try {
          await session.signIn(password());
        } catch (error) {
          await refuse(ApiProblem.from(error));
        }
      }

      if (session.state() === 'setup_required') {
        await options.resetRequired?.();
      }
    },
  });

  return {
    password,
    feedback,
    wrongTries: wrongTries.asReadonly(),
    wait,
  };
}
