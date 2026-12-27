import { DOCUMENT, DestroyRef, computed, inject, signal } from '@angular/core';
import { defer, map } from 'rxjs';

import { ApiClient } from '../../core/api/api-client';
import { RequestKey } from '../../core/api/idempotency';
import { SessionInfo, SessionStore, StartWith } from '../../core/auth/session-store';
import { SaveEnd, SaveWatcher, TrackedSave } from '../../core/saves/tracked-save';

const LOOK_UP_EVERY_MS = 10_000;

/**
 * "Finish setup" from the first try until its result is known. It is a tracked save like every
 * other, but its look-up needs no session, so `PendingSaves` can't do it. Nothing of it is kept in
 * the browser. Call in an injection context.
 */
export function createSetupAttempt(ended: (end: SaveEnd<SessionInfo>) => void) {
  const api = inject(ApiClient);
  const session = inject(SessionStore);
  const document = inject(DOCUMENT);

  const requestKey = new RequestKey();
  const current = signal<TrackedSave<SessionInfo> | null>(null);
  let timer: ReturnType<typeof setTimeout> | undefined;

  const watcher: SaveWatcher = {
    unanswered: (save) => void lookUp(save),
    ended: () => clearTimeout(timer),
    lookUp: (save) => lookUp(save),
    readOutcome: (key) =>
      api
        .post('/api/v1/auth/setup/{key}/outcome', { path: { key } })
        .pipe(map(({ state, problem }) => ({ state, problem: problem ?? null, result: null }))),
  };

  async function lookUp(save: TrackedSave<unknown>): Promise<void> {
    // Not under a second try: the look-up would close its key.
    if (Date.now() >= save.notBeforeMs && !save.isSending) {
      await save.lookUp();
    }

    clearTimeout(timer);

    if (!save.hasEnded && !save.isForgotten) {
      const waitMs = Math.max(LOOK_UP_EVERY_MS, save.notBeforeMs - Date.now());

      timer = setTimeout(() => void lookUp(save), waitMs);
    }
  }

  const lookUpWhenVisible = () => {
    const save = current();

    if (!document.hidden && save?.isWaiting()) {
      void lookUp(save as TrackedSave<unknown>);
    }
  };

  document.addEventListener('visibilitychange', lookUpWhenVisible);

  inject(DestroyRef).onDestroy(() => {
    clearTimeout(timer);
    current()?.forget();
    document.removeEventListener('visibilitychange', lookUpWhenVisible);
  });

  return {
    /** From the first try until the result is known. */
    isPending: computed(() => current() !== null),

    hasNoAnswer: computed(() => current()?.isWaiting() ?? false),

    async start(setupCode: string, password: string, startWith: StartWith): Promise<void> {
      if (current()) {
        return;
      }

      const save = new TrackedSave<SessionInfo>(
        {
          key: requestKey.keyFor({ setupCode, password, startWith }),
          send: (key) => defer(() => session.setup(setupCode, password, startWith, key)),
        },
        watcher,
      );

      current.set(save);

      void save.ended.then((end) => {
        // A result is known, so the next try is a new request.
        requestKey.reset();
        current.set(null);
        ended(end);
      });

      await save.send();
    },

    /** "Check again". */
    async checkAgain(): Promise<void> {
      const save = current();

      if (save) {
        await lookUp(save as TrackedSave<unknown>);
      }
    },
  };
}
