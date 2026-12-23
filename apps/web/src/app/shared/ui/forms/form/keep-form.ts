import { Signal, effect, inject, untracked } from '@angular/core';
import { Router } from '@angular/router';

import { randomId } from '../../../../core/api/random-id';
import { PendingSaves } from '../../../../core/saves/pending-saves';
import { UnsettledForm, closedForm, keptSaveOf } from './closed-form';
import { EditFormOptions } from './edit-form-types';
import { FormDrafts } from './form-drafts';
import { FormToKeep, draftOf } from './kept-values';

interface OpenForm<Model, Saved> {
  /** What has to survive the form and a reload. */
  unsettled: Signal<UnsettledForm<Model, Saved> | null>;

  /** Typed and never sent, so it only has to survive the sign-in page. */
  unsent: Signal<Omit<FormToKeep<Model>, 'endedKey'> | null>;
}

/**
 * Keeps what is in an open form as text in this tab, for as long as that is needed, and hands it to
 * `PendingSaves` when the form closes. Call in an injection context.
 */
export function keepForm<Model extends object, Saved>(
  options: EditFormOptions<Model, Saved>,
  { unsettled, unsent }: OpenForm<Model, Saved>,
) {
  const { id, fields, keepsNothing = false } = options;
  const pending = inject(PendingSaves);
  const drafts = inject(FormDrafts);
  const router = inject(Router);

  /** The first save after the sign-in gets the key after this one, also in a copy of the tab. */
  const draftKey = randomId();
  let isKeptOverReload = false;
  let hasDraft = false;

  /** Null for a form that keeps nothing. */
  function textOf(form: UnsettledForm<Model, Saved>) {
    const address = untracked(() => router.url);

    return keepsNothing ? null : keptSaveOf(options, form, address);
  }

  /** Only what this form kept: before the sign-in there can be something of an earlier page. */
  function forgetOverReload(): void {
    if (isKeptOverReload) {
      isKeptOverReload = false;
      pending.forgetOverReload(id);
    }
  }

  function forgetDraft(): void {
    if (hasDraft) {
      hasDraft = false;
      drafts.forget(id);
    }
  }

  effect(() => {
    const form = unsettled();
    const text = form && textOf(form);

    if (text) {
      isKeptOverReload = true;
      pending.keepOverReload(text);
    } else {
      forgetOverReload();
    }
  });

  effect(() => {
    const form = unsent();

    if (form && drafts.needsSignIn() && !keepsNothing) {
      hasDraft = true;
      drafts.keep(id, draftOf(fields, { ...form, endedKey: draftKey }, 'storage'));
    } else {
      forgetDraft();
    }
  });

  return {
    /** The form goes on with what an earlier page or form kept, so it is this one's to forget. */
    tookOver: () => (isKeptOverReload = true),

    /** `mayGoOn`: the save is still open, or nobody chose to lose it. */
    close(form: UnsettledForm<Model, Saved> | null, mayGoOn: boolean): void {
      // When the session ends the page goes without a question.
      if (form && (mayGoOn || (drafts.needsSignIn() && !keepsNothing))) {
        pending.keep(closedForm(options, form, textOf(form), forgetDraft));
      } else {
        forgetOverReload();
      }
    },

    forgetDraft,
  };
}
