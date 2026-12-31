import { Injector, effect, untracked } from '@angular/core';
import { Router } from '@angular/router';

import { Toasts } from '../../shared/ui/toast/toasts';
import { ApiProblem, ApiProblemDetails } from '../api/problem';
import { SessionStore } from '../auth/session-store';
import type { ClosedForm, PendingSaves } from './pending-saves';
import { ItemRef, TypedField, areTypedFields, isItemRef } from './typed-text';

/**
 * A save that isn't settled, as text: it survives a reload of the page. Whoever makes one leaves
 * out passwords, codes and files.
 */
export interface KeptSave {
  id: string;
  name: string;
  title: string;
  about: string;

  /** After "No answer about": "adding Black E". */
  doing: string;

  /** "Black E added" */
  savedText: string;

  /** The page or drawer with the form. */
  address: string;
  key: string;

  /** Why it isn't saved; null when nobody knows whether it is. */
  problem: ApiProblemDetails | null;

  /** What the form needs to show the same again. */
  contents: unknown;

  /** See `UnsavedThing`. Without chosen files: not even their names are kept over a reload. */
  item?: ItemRef;
  changes?: readonly TypedField[];
}

const TEXTS = ['id', 'name', 'title', 'about', 'doing', 'savedText', 'address', 'key'] as const;

/** False for a text that is damaged. Whether `contents` fit is for the form to say. */
export function isKeptSave(value: unknown): value is KeptSave {
  if (typeof value !== 'object' || value === null) {
    return false;
  }

  const kept = value as Partial<KeptSave>;
  const { problem } = kept;
  const isProblem =
    typeof problem === 'object' &&
    (problem === null || (typeof problem.code === 'string' && typeof problem.detail === 'string'));

  const isItemKept = kept.item === undefined || isItemRef(kept.item);
  const areChangesKept = kept.changes === undefined || areTypedFields(kept.changes);

  return (
    isProblem &&
    isItemKept &&
    areChangesKept &&
    typeof kept.contents === 'object' &&
    kept.contents !== null &&
    TEXTS.every((key) => typeof kept[key] === 'string')
  );
}

export function keptProblem(problem: ApiProblem): ApiProblemDetails {
  const { kind, status, code, detail, fieldErrors, context, correlationId, isAboutKey } = problem;

  return { kind, status, code, detail, fieldErrors, context, correlationId, isAboutKey };
}

/**
 * Goes on with a save after the page was loaded again. Its form isn't there, so it is looked up by
 * its key and speaks through toasts, until its form opens and takes over.
 */
export function restoreClosedForm(
  kept: KeptSave,
  pending: PendingSaves,
  injector: Injector,
): ClosedForm<unknown, unknown> {
  const { id, name, title, about, doing, savedText, address, key, contents, item, changes } = kept;
  const problem = kept.problem && new ApiProblem(kept.problem);
  const save = pending.start<unknown>({
    key,
    send: null,
    startsUnanswered: problem === null,
    startsRefused: problem ?? undefined,
  });
  const toasts = injector.get(Toasts);
  const { state } = injector.get(SessionStore);
  let toastId: number | null = null;

  const closeNotice = () => {
    if (toastId !== null) {
      toasts.close(toastId);
      toastId = null;
    }
  };

  // Not on the sign-in page: it names what was typed.
  const notice = effect(
    () => {
      const isShown = save.isWaiting() && state() === 'signed_in';

      untracked(() => {
        if (!isShown) {
          // A success takes its place by itself.
          if (!save.hasEnded) {
            closeNotice();
          }

          return;
        }

        toastId ??= toasts.noAnswer(`No answer about ${doing}. It may have worked.`, {
          action: { label: 'Check again', staysOpen: true, run: () => pending.lookUp(save) },
        });
      });
    },
    { injector },
  );
  const endNotice = () => {
    notice.destroy();
    closeNotice();
  };

  void save.ended.then((end) => {
    if (end.kind !== 'done') {
      endNotice();
    }
  });

  return {
    id,
    name,
    title,
    about,
    item,
    changes,
    reopen: () => void injector.get(Router).navigateByUrl(address),
    contents,
    save: problem ? null : save,
    restoredSave: save,
    problem,
    kept,
    saved: () => {
      notice.destroy();
      toasts.success(savedText, { inPlaceOf: toastId });
    },
    taken: endNotice,
    released: endNoticeUnlessSaved,
  };

  /** Discarded, or signed out. After a success the toast is replaced instead. */
  function endNoticeUnlessSaved(): void {
    if (!save.hasEnded) {
      endNotice();
    }
  }
}
