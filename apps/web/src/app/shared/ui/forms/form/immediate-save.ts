import { DestroyRef, Signal, computed, inject, linkedSignal, signal } from '@angular/core';
import { Observable, take } from 'rxjs';

import { UserIntent } from '../../../../core/api/idempotency';
import { ApiProblem } from '../../../../core/api/problem';
import { withAnswerLimit } from './answer-limit';

const SEND_AFTER_MS = 300;

export type ImmediateSaveStatus = 'idle' | 'saving' | 'saved' | 'failed';

export interface ImmediateSaveOptions<State> {
  /** Reads the state the server last told us. */
  current: () => State;
  send: (state: State, idempotencyKey: string) => Observable<unknown>;
  same?: (first: State, second: State) => boolean;
}

export interface ImmediateSave<State> {
  /** What to show: the owner's latest choice, else the server's state. */
  readonly state: Signal<State>;
  readonly status: Signal<ImmediateSaveStatus>;
  readonly problem: Signal<ApiProblem | null>;
  set(state: State): void;
}

/**
 * For a switch, star or tag, which save without a button (P7.11). The change shows at once. Of
 * quick taps in a row only the last state is sent, 300 ms after it; when that fails the control
 * goes back to the state the server has. Call in an injection context.
 */
export function createImmediateSave<State>(
  options: ImmediateSaveOptions<State>,
): ImmediateSave<State> {
  const same = options.same ?? Object.is;
  const intent = new UserIntent();
  const confirmed = linkedSignal(options.current);
  const wanted = signal<{ state: State } | null>(null);
  const status = signal<ImmediateSaveStatus>('idle');
  const problem = signal<ApiProblem | null>(null);

  let timer: ReturnType<typeof setTimeout> | undefined;
  let isSending = false;

  // After a request without an answer the server may have either state.
  let isUncertain = false;

  const finish = (result: ImmediateSaveStatus) => {
    wanted.set(null);
    status.set(result);
  };

  const sendWanted = () => {
    timer = undefined;

    const target = wanted();

    // One request at a time, so that a slow older answer can't win.
    if (!target || isSending) {
      return;
    }

    if (!isUncertain && same(target.state, confirmed())) {
      finish('idle');
      return;
    }

    isSending = true;

    const settle = (after: () => void) => {
      isSending = false;

      const isLatest = wanted() === target;

      after();

      if (!isLatest && timer === undefined) {
        sendWanted();
      }
    };

    intent
      .run(target.state, (key) => withAnswerLimit(options.send(target.state, key)).pipe(take(1)))
      .subscribe({
        complete: () =>
          settle(() => {
            confirmed.set(target.state);
            isUncertain = false;

            if (wanted() === target) {
              finish('saved');
            }
          }),
        error: (error: unknown) =>
          settle(() => {
            const failure = ApiProblem.from(error);

            isUncertain ||= failure.isConnectionProblem;

            if (wanted() === target) {
              problem.set(failure);
              finish('failed');
            }
          }),
      });
  };

  inject(DestroyRef).onDestroy(() => {
    // Leaving the page within the 300 ms must not lose the change.
    if (timer !== undefined) {
      clearTimeout(timer);
      sendWanted();
    }
  });

  return {
    state: computed(() => {
      const target = wanted();

      return target ? target.state : confirmed();
    }),
    status: status.asReadonly(),
    problem: problem.asReadonly(),
    set: (state) => {
      wanted.set({ state });
      problem.set(null);
      status.set('saving');
      clearTimeout(timer);
      timer = setTimeout(sendWanted, SEND_AFTER_MS);
    },
  };
}
