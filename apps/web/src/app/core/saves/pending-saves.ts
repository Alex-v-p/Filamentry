import {
  DOCUMENT,
  DestroyRef,
  Injectable,
  Injector,
  Signal,
  computed,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { Observable } from 'rxjs';

import { ApiProblem } from '../api/problem';
import { randomId } from '../api/random-id';
import { SessionStore } from '../auth/session-store';
import { KeptSave, keptProblem, restoreClosedForm } from './kept-save';
import { SaveOutcome, SaveOutcomes } from './save-outcomes';
import { TabStorage } from './tab-storage';
import type { ItemRef, TypedField } from './typed-text';
import { SaveOptions, SaveWatcher, TrackedSave } from './tracked-save';

/** A change that is known not to be stored; its values are kept until the tab closes. */
export interface UnsavedThing {
  id: string;

  /** What it is, as the messages call it in a sentence: "Black E", "the weight of Black B". */
  name: string;

  /** Its line in a list: "Black E", "356 g". */
  title: string;

  /** What the change is about: "New spool", "Weight of Black B". */
  about: string;

  /** Opens the form again with the values that were typed. */
  reopen: () => void;

  /** The record the change belongs to; missing when there is none yet. */
  item?: ItemRef;

  /** The fields the owner changed, in the order of the form. Never passwords or setup codes. */
  changes?: readonly TypedField[];
}

/** A form that is gone from the screen while its values are not known to be saved. */
export interface ClosedForm<Contents, Saved> extends UnsavedThing {
  /** What the form needs to show the same again. Never passwords. */
  contents: Contents;

  /** The save without a result; null when it is already known that nothing was saved. */
  save: TrackedSave<Saved> | null;

  /** Why it isn't saved, once that is known. */
  problem: ApiProblem | null;

  /** The normal message, such as "Black E added" with Undo. */
  saved: (saved: Saved) => void;

  /** Nothing has to be kept any more: it was saved after all, or the person let it go. */
  released: () => void;

  /** The same as text, for a reload; null when the form keeps nothing. */
  kept?: KeptSave | null;

  /** After a reload: the save to go on with, also when it has ended. */
  restoredSave?: TrackedSave<Saved> | null;

  /** Its form opened again and speaks for itself. */
  taken?: () => void;
}

type AnyClosedForm = ClosedForm<unknown, unknown>;

const LOOK_UP_EVERY_MS = 10_000;

const KEPT = 'filamentry.unsettled.';

/**
 * The saves that have not ended: still waiting for an answer, or known to be unsaved. They outlive
 * the form that sent them, and in this tab also a reload.
 *
 * It uses HTTP, and every HTTP answer is reported to `Connection`, so `Connection` must not inject
 * it up front: it takes it from its `Injector` when it needs it.
 */
@Injectable({ providedIn: 'root' })
export class PendingSaves {
  private readonly injector = inject(Injector);

  private readonly document = inject(DOCUMENT);

  private readonly waitingSaves = signal<readonly TrackedSave<unknown>[]>([]);

  /** Sent, and without a result yet; most of them get their answer at once. */
  private readonly openSaves = signal<readonly TrackedSave<unknown>[]>([]);

  /** Changes that already show, and are sent in a moment. */
  private readonly upcoming = signal<readonly object[]>([]);

  private readonly timesDiscarded = signal(0);

  private readonly closedForms = signal<readonly AnyClosedForm[]>([]);

  private readonly storage = inject(TabStorage);

  /** From before the page was loaded. They wait until the owner is signed in. */
  private toRestore: readonly KeptSave[];

  private readonly hasRestored = signal(false);

  /** True once the saves from before a reload are back. */
  readonly restored = this.hasRestored.asReadonly();

  private readonly timers = new Map<TrackedSave<unknown>, ReturnType<typeof setTimeout>>();

  private followsSession = false;

  private isDestroyed = false;

  /** How many saves are still being looked up. */
  readonly waiting: Signal<number> = computed(() => this.waitingSaves().length);

  /** What was typed in forms that are closed by now, and isn't saved. The oldest comes first. */
  readonly unsaved: Signal<readonly UnsavedThing[]> = computed(() =>
    this.closedForms().filter(({ save }) => save === null),
  );

  /**
   * Whether leaving the app now would lose something typed, or the result of a save or action: also
   * while its first try is on its way.
   */
  readonly hasAny: Signal<boolean> = computed(
    () =>
      this.openSaves().length > 0 || this.upcoming().length > 0 || this.closedForms().length > 0,
  );

  /** Rises with `discardAll`: a form that is saving then has to let go of its values too. */
  readonly discards = this.timesDiscarded.asReadonly();

  private readonly watcher: SaveWatcher = {
    unanswered: (save) => this.follow(save),
    ended: (save) => this.stopFollowing(save),
    lookUp: (save) => this.lookUp(save),
    // Not before it is needed, for the same reason as above.
    readOutcome: (key): Observable<SaveOutcome> => this.injector.get(SaveOutcomes).read(key),
  };

  private readonly askBrowser = (event: BeforeUnloadEvent) => event.preventDefault();

  constructor() {
    const lookUpWhenVisible = () => {
      if (!this.document.hidden) {
        void this.lookUpNow();
      }
    };

    this.document.addEventListener('visibilitychange', lookUpWhenVisible);

    this.toRestore = this.storage.claimUnsettled();

    if (this.toRestore.length > 0) {
      this.restoreAfterSignIn();
    }

    effect(() => {
      if (this.storage.signedOutElsewhere() > 0) {
        untracked(() => this.letGoOfEverything());
      }
    });

    inject(DestroyRef).onDestroy(() => {
      this.isDestroyed = true;
      this.document.removeEventListener('visibilitychange', lookUpWhenVisible);
      this.document.defaultView?.removeEventListener('beforeunload', this.askBrowser);
      this.timers.forEach((timer) => clearTimeout(timer));
      this.timers.clear();
      // The answer limit of a try can end after this.
      this.openSaves().forEach((save) => save.forget());
    });
  }

  /** One quick JSON write. Keep this handle while unanswered, even if a refresh changes defaults. */
  startQuick<Body extends object, Saved>(
    body: Body,
    send: (body: Body, key: string) => Observable<Saved>,
    readSaved?: SaveOptions<Saved>['readSaved'],
  ): TrackedSave<Saved> {
    const snapshot = structuredClone(body);

    return this.start({
      send: (key) => send(structuredClone(snapshot), key),
      readSaved,
    });
  }

  /** One request that is followed until its result is known. Send it with `send()`. */
  start<Saved>(options: Omit<SaveOptions<Saved>, 'key'> & { key?: string }): TrackedSave<Saved> {
    const save = new TrackedSave<Saved>(
      { ...options, key: options.key ?? randomId() },
      this.watcher,
    );
    const open = save as TrackedSave<unknown>;

    if (!save.hasEnded) {
      this.openSaves.update((saves) => [...saves, open]);
      this.askBeforeLeaving();
    }

    return save;
  }

  /** A change shows already and is sent in a moment. Returns what to call once it is. */
  announce(): () => void {
    const change = {};

    this.upcoming.update((changes) => [...changes, change]);
    this.askBeforeLeaving();

    return () => {
      this.upcoming.update((changes) => changes.filter((other) => other !== change));
      this.askBeforeLeaving();
    };
  }

  /** Goes on for a form that closed. Its values stay until they are saved, taken or dropped. */
  keep<Contents, Saved>(form: ClosedForm<Contents, Saved>): void {
    const kept = form as unknown as AnyClosedForm;

    this.closedForms.update((forms) => [...forms.filter(({ id }) => id !== form.id), kept]);
    this.askBeforeLeaving();
    this.write(kept);

    void form.save?.ended.then((end) => {
      // The form was opened again, or dropped.
      if (!this.closedForms().includes(kept)) {
        return;
      }

      if (end.kind === 'refused' || end.kind === 'closed') {
        const unsaved = {
          ...kept,
          save: null,
          problem: end.problem,
          kept: kept.kept && { ...kept.kept, problem: keptProblem(end.problem) },
        };

        this.replace(kept, unsaved);
        this.write(unsaved);
        return;
      }

      this.replace(kept, null);
      this.erase(kept);
      kept.released();

      if (end.kind === 'done') {
        form.saved(end.saved as Saved);
      }
    });
  }

  /** For a form that is open: its save has to survive a reload too. */
  keepOverReload(kept: KeptSave): void {
    this.storage.followSession();
    this.storage.keep(KEPT, kept.id, kept);
  }

  forgetOverReload(id: string): void {
    this.storage.forget(KEPT, id);
  }

  /** The same form opens again: it goes on with what was typed, and with its save. */
  take<Contents, Saved>(
    id: string,
    fits: (contents: unknown) => boolean = () => true,
  ): ClosedForm<Contents, Saved> | null {
    if (this.toRestore.length > 0 && this.isSignedIn()) {
      this.restore();
    }

    const found = untracked(this.closedForms).find((form) => form.id === id);

    if (!found) {
      return null;
    }

    // Damaged in the browser's storage, so of no use to the form. Its look-up still says how it
    // ended. What a form of this page left behind always fits.
    if (found.restoredSave && !fits(found.contents)) {
      this.erase(found);
      this.replace(found, found.save && { ...found, kept: null });
      return null;
    }

    this.replace(found, null);
    found.taken?.();

    return found as unknown as ClosedForm<Contents, Saved>;
  }

  /** Asks about everything that waits, without waiting for the next turn. */
  async lookUpNow(): Promise<void> {
    await Promise.all(untracked(this.waitingSaves).map((save) => this.lookUp(save)));
  }

  /** Asks about one save now, for "Check again". Takes at most 15 s. */
  async lookUp<Saved>(asked: TrackedSave<Saved>): Promise<void> {
    const save = asked as TrackedSave<unknown>;

    // During a second try the look-up would close the key under it.
    const mayAsk =
      Date.now() >= save.notBeforeMs &&
      !save.isSending &&
      !this.document.hidden &&
      !this.isSignedOut();

    if (mayAsk) {
      await save.lookUp();
    }

    this.lookUpLater(save);
  }

  /** Forgets these, once the person has chosen to lose them. What came since then stays. */
  discardUnsaved(things: readonly UnsavedThing[]): void {
    const dropped = this.closedForms().filter((form) => things.includes(form));

    this.closedForms.update((forms) => forms.filter((form) => !dropped.includes(form)));
    this.askBeforeLeaving();
    dropped.forEach((form) => {
      this.erase(form);
      form.released();
    });
  }

  /**
   * Forgets everything, for signing out: also what is still being looked up, and a first try that
   * is on its way, which may not come back with a message or a look-up either.
   */
  discardAll(): void {
    this.storage.signOut();
    this.letGoOfEverything();
  }

  private letGoOfEverything(): void {
    const forms = this.closedForms();

    this.openSaves().forEach((save) => {
      save.forget();
      this.stopFollowing(save);
    });
    this.upcoming.set([]);
    this.timesDiscarded.update((count) => count + 1);
    this.closedForms.set([]);
    this.toRestore = [];
    this.askBeforeLeaving();
    forms.forEach((form) => form.released());
  }

  private restoreAfterSignIn(): void {
    const isSignedIn = computed(() => this.injector.get(SessionStore).state() === 'signed_in');

    effect(() => {
      if (isSignedIn()) {
        untracked(() => this.restore());
      }
    });
  }

  private restore(): void {
    const { toRestore } = this;

    this.toRestore = [];
    toRestore.forEach((kept) => this.keep(restoreClosedForm(kept, this, this.injector)));
    this.hasRestored.set(true);
  }

  private write({ kept }: AnyClosedForm): void {
    if (kept) {
      this.keepOverReload(kept);
    }
  }

  private erase({ id, kept }: AnyClosedForm): void {
    if (kept) {
      this.forgetOverReload(id);
    }
  }

  private isSignedIn(): boolean {
    return untracked(this.injector.get(SessionStore).state) === 'signed_in';
  }

  private replace(form: AnyClosedForm, by: AnyClosedForm | null): void {
    this.closedForms.update((forms) =>
      forms.flatMap((other) => (other === form ? (by ? [by] : []) : [other])),
    );
    this.askBeforeLeaving();
  }

  private follow(save: TrackedSave<unknown>): void {
    if (!untracked(this.waitingSaves).includes(save)) {
      this.waitingSaves.update((saves) => [...saves, save]);
      this.askBeforeLeaving();
    }

    this.goOnAfterSignIn();
    void this.lookUp(save);
  }

  private stopFollowing(save: TrackedSave<unknown>): void {
    clearTimeout(this.timers.get(save));
    this.timers.delete(save);
    this.waitingSaves.update((saves) => saves.filter((other) => other !== save));
    this.openSaves.update((saves) => saves.filter((other) => other !== save));
    this.askBeforeLeaving();
  }

  private lookUpLater(save: TrackedSave<unknown>): void {
    clearTimeout(this.timers.get(save));

    if (this.isDestroyed || !untracked(this.waitingSaves).includes(save)) {
      this.timers.delete(save);
      return;
    }

    const waitMs = Math.max(LOOK_UP_EVERY_MS, save.notBeforeMs - Date.now());

    this.timers.set(
      save,
      setTimeout(() => void this.lookUp(save), waitMs),
    );
  }

  private isSignedOut(): boolean {
    const state = untracked(this.injector.get(SessionStore).state);

    return state === 'signed_out' || state === 'setup_required';
  }

  private goOnAfterSignIn(): void {
    if (this.followsSession) {
      return;
    }

    this.followsSession = true;

    const { state } = this.injector.get(SessionStore);
    let previous = untracked(state);

    effect(
      () => {
        const current = state();
        const hasSignedIn = current === 'signed_in' && previous !== 'signed_in';

        previous = current;

        if (hasSignedIn) {
          untracked(() => void this.lookUpNow());
        }
      },
      { injector: this.injector },
    );
  }

  /** Only while needed: with this listener a browser can't keep the page ready for Back. */
  private askBeforeLeaving(): void {
    const window = this.document.defaultView;

    window?.removeEventListener('beforeunload', this.askBrowser);

    if (untracked(this.hasAny) && !this.isDestroyed) {
      window?.addEventListener('beforeunload', this.askBrowser);
    }
  }
}
