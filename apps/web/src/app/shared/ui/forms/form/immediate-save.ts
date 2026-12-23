import {
  DestroyRef,
  Signal,
  computed,
  inject,
  linkedSignal,
  signal,
  untracked,
} from '@angular/core';
import { Observable, defer, firstValueFrom } from 'rxjs';

import { ApiProblem } from '../../../../core/api/problem';
import { withAnswerLimit } from '../../../../core/saves/answer-limit';
import { PendingSaves } from '../../../../core/saves/pending-saves';
import { isStale } from '../../../../core/saves/save-rules';
import { SaveEnd } from '../../../../core/saves/tracked-save';
import { Toasts } from '../../toast/toasts';

const SEND_AFTER_MS = 300;

/** `checking`: no answer, so the app looks up what is saved. */
export type ImmediateSaveStatus = 'idle' | 'saving' | 'checking' | 'saved' | 'failed';

export interface ImmediateSaveOptions<State> {
  /** What it is, for a message after the page was left: "Suggest tags". */
  name: string;

  /** Reads the state the server last told us. */
  current: () => State;

  send: (state: State, idempotencyKey: string) => Observable<unknown>;

  /**
   * For a record with a version: reads it again, so that the next `send` uses that version. Used
   * after a save without an answer, and for "Show newest".
   */
  readNewest?: () => Observable<State>;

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
 * quick taps in a row only the last state is sent, 300 ms after it.
 *
 * The server says no: the control goes back. No answer: it stays as it was set until the look-up
 * knows; what is tapped meanwhile is sent after that. Call in an injection context.
 */
export function createImmediateSave<State>(
  options: ImmediateSaveOptions<State>,
): ImmediateSave<State> {
  const same = options.same ?? Object.is;
  const toasts = inject(Toasts);
  const pending = inject(PendingSaves);
  const confirmed = linkedSignal(options.current);
  const wanted = signal<{ state: State } | null>(null);
  const status = signal<ImmediateSaveStatus>('idle');
  const problem = signal<ApiProblem | null>(null);

  let timer: ReturnType<typeof setTimeout> | undefined;
  let isSending = false;
  let isLeft = false;

  const finish = (result: ImmediateSaveStatus) => {
    wanted.set(null);
    status.set(result);
  };

  const readNewest = async () => {
    if (!options.readNewest) {
      return;
    }

    try {
      confirmed.set(await firstValueFrom(withAnswerLimit(defer(options.readNewest))));
    } catch {
      // What the save itself told is still right.
    }
  };

  const showNewest = async () => {
    await readNewest();

    if (!isSending && timer === undefined) {
      finish('idle');
      problem.set(null);
    }
  };

  /** Nothing was saved, so the control goes back and says why. */
  const takeBack = (target: { state: State }, refusal: ApiProblem) => {
    // The control follows the server again.
    finish('failed');

    if (isStale(refusal) && options.readNewest) {
      status.set('idle');
      toasts.error('Changed on another device', {
        action: { label: 'Show newest', run: showNewest },
      });
      return;
    }

    problem.set(refusal);

    if (isLeft) {
      // There is no control any more to say it.
      toasts.error(`${options.name} isn’t saved. ${refusal.detail}`, {
        action: { label: 'Try again', run: () => set(target.state) },
      });
    }
  };

  const settle = async (
    target: { state: State },
    end: SaveEnd<unknown>,
    wasUnanswered: boolean,
  ) => {
    const isSaved = end.kind === 'done' || end.kind === 'removed';

    if (isSaved) {
      confirmed.set(target.state);
    }

    // So that the next change isn't refused because of this one.
    if (wasUnanswered) {
      await readNewest();
    }

    isSending = false;

    if (untracked(wanted) !== target) {
      // Tapped again meanwhile: that is the state that counts.
      status.set('saving');

      if (timer === undefined) {
        void sendWanted();
      }
    } else if (isSaved) {
      finish('saved');
    } else {
      takeBack(target, end.problem);
    }
  };

  async function sendWanted(): Promise<void> {
    timer = undefined;

    const target = untracked(wanted);

    // One request at a time, so that a slow older answer can't win.
    if (!target || isSending) {
      return;
    }

    if (same(target.state, untracked(confirmed))) {
      finish('idle');
      return;
    }

    isSending = true;

    const save = pending.start({ send: (key) => options.send(target.state, key) });
    const end = await save.send();

    if (end) {
      await settle(target, end, false);
      return;
    }

    status.set('checking');
    await settle(target, await save.ended, true);
  }

  function set(state: State): void {
    wanted.set({ state });
    problem.set(null);
    status.update((current) => (isSending && current === 'checking' ? current : 'saving'));
    clearTimeout(timer);

    if (isLeft) {
      void sendWanted();
    } else {
      timer = setTimeout(() => void sendWanted(), SEND_AFTER_MS);
    }
  }

  inject(DestroyRef).onDestroy(() => {
    isLeft = true;

    // Leaving the page within the 300 ms must not lose the change.
    if (timer !== undefined) {
      clearTimeout(timer);
      void sendWanted();
    }
  });

  return {
    state: computed(() => {
      const target = wanted();

      return target ? target.state : confirmed();
    }),
    status: status.asReadonly(),
    problem: problem.asReadonly(),
    set,
  };
}
