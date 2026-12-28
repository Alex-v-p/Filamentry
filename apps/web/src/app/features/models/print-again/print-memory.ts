/**
 * What outlives the drawer: its choices while another form (weigh, add a spool, confirm) takes its
 * place, and a save of which the outcome isn't known yet.
 */
import { Injectable, inject, signal } from '@angular/core';
import { Observable, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { KeptSave } from '../../../core/saves/kept-save';
import { PendingSaves } from '../../../core/saves/pending-saves';
import type { SaveEnd, TrackedSave } from '../../../core/saves/tracked-save';
import { modelLinks } from '../data/model-links';
import type { Choices } from './print-choices';
import type { PrintAgain, PrintWish } from './print-types';

/** The figures that were on screen when the owner started typing. */
export interface TypedAgainst {
  revision: string;

  basis: string;
}

export interface Kept {
  choices: Choices;

  started: Choices;

  typedAgainst: TypedAgainst | null;

  /** Why an earlier save, of before a reload, wasn't stored. */
  problem?: string;
}

/** What is sent, word for word, so that it can be sent again with the same key. */
export type PrintRequest =
  | { action: 'add'; body: { wish: PrintWish; basis: string } }
  | { action: 'figures'; body: { wish: PrintWish; figures_basis: string } };

/** What was on screen when it was sent, to show the same when the drawer is opened again. */
export type Shown = Kept & { answer: PrintAgain };

/** "Add to plan" or "Save figures", from the moment it is sent until its outcome is known. */
export interface UnsettledSave {
  action: PrintRequest['action'];

  /** It holds the key, and `PendingSaves` looks it up. */
  save: TrackedSave<unknown>;

  shown: Shown;

  /** Says how it ended. The newest drawer that shows it sets this. */
  tell: (end: SaveEnd<unknown>) => boolean;

  /** What `tell` answered: whether all that was asked is saved. */
  outcome: Promise<boolean>;
}

/** What a reload keeps of it, as text. */
interface KeptPrintSave {
  request: PrintRequest;

  shown: Shown;
}

const TEXTS = {
  add: {
    name: 'the print for your planning list',
    title: 'A print for your planning list',
    doing: 'adding a print to your planning list',
    savedText: 'Added to your planning list',
    notSaved: 'Not added.',
  },
  figures: {
    name: 'the figures of a print',
    title: 'Figures of a print',
    doing: 'saving the figures',
    savedText: 'Figures saved',
    notSaved: 'The figures aren’t saved.',
  },
} as const;

@Injectable({ providedIn: 'root' })
export class PrintMemory {
  private readonly api = inject(ApiClient);

  private readonly pending = inject(PendingSaves);

  private readonly timesStored = signal(0);

  /** Rises when a drawer has stored something that the model page shows. */
  readonly stored = this.timesStored.asReadonly();

  /** Rises once, when the saves from before a reload are back. */
  readonly restored = this.pending.restored;

  private readonly kept = new Map<string, Kept>();

  private readonly unsettled = new Map<string, UnsettledSave>();

  noteStored(): void {
    this.timesStored.update((times) => times + 1);
  }

  /** One per model: while its outcome is unknown, the drawer sends no other. */
  start(
    modelId: string,
    key: string,
    kept: KeptPrintSave,
    tell: UnsettledSave['tell'],
  ): UnsettledSave {
    // It also looks the result up by the key, until it knows.
    const save = this.pending.start<unknown>({ key, ...this.optionsOf(modelId, kept.request) });

    this.pending.keepOverReload(textOf(modelId, key, kept));

    return this.hold(modelId, { action: kept.request.action, save, shown: kept.shown, tell });
  }

  private hold(modelId: string, sent: Omit<UnsettledSave, 'outcome'>): UnsettledSave {
    const held = sent as UnsettledSave;

    held.outcome = held.save.ended.then((end) => {
      this.unsettled.delete(modelId);
      this.pending.forgetOverReload(keptId(modelId));

      return held.tell(end);
    });
    this.unsettled.set(modelId, held);

    return held;
  }

  unsettledOf(modelId: string): UnsettledSave | null {
    const held = this.unsettled.get(modelId);

    // Forgotten with the sign-out: nobody looks it up any more.
    return held && !held.save.isForgotten ? held : this.takeFromBeforeReload(modelId);
  }

  /** `PendingSaves` looks it up since the reload; from now on the drawer speaks for it. */
  private takeFromBeforeReload(modelId: string): UnsettledSave | null {
    const form = this.pending.take<KeptPrintSave, unknown>(keptId(modelId), isKeptPrintSave);

    if (!form) {
      return null;
    }

    const { request, shown } = form.contents;

    // Known by now not to be stored: what was chosen is there again, to send anew.
    if (!form.save) {
      const problem = `${TEXTS[request.action].notSaved} ${form.problem?.detail ?? ''}`.trim();

      this.pending.forgetOverReload(keptId(modelId));
      this.keep(modelId, { ...shown, problem });

      return null;
    }

    form.save.equip(this.optionsOf(modelId, request));

    // The drawer that asks for it sets its own `tell` at once.
    return this.hold(modelId, {
      action: request.action,
      save: form.save,
      shown,
      tell: () => false,
    });
  }

  private optionsOf(modelId: string, request: PrintRequest) {
    const path = { model_id: modelId };

    if (request.action === 'add') {
      return {
        send: (idempotencyKey: string): Observable<unknown> =>
          this.api.post('/api/v1/catalogue/models/{model_id}/print-again/plan-item', {
            path,
            body: request.body,
            idempotencyKey,
          }),
      };
    }

    return {
      send: (idempotencyKey: string): Observable<unknown> =>
        this.api.post('/api/v1/catalogue/models/{model_id}/print-again/figures', {
          path,
          body: request.body,
          idempotencyKey,
        }),
      readSaved: (result: unknown) => of(result),
    };
  }

  keep(modelId: string, value: Kept): void {
    this.kept.set(modelId, value);
  }

  /** Only once: a drawer that is opened later starts anew. */
  take(modelId: string): Kept | null {
    const value = this.kept.get(modelId) ?? null;

    this.kept.delete(modelId);

    return value;
  }
}

function keptId(modelId: string): string {
  return `print-again-${modelId}`;
}

function textOf(modelId: string, key: string, contents: KeptPrintSave): KeptSave {
  const { name, title, doing, savedText } = TEXTS[contents.request.action];

  return {
    id: keptId(modelId),
    name,
    title,
    about: 'Print again',
    doing,
    savedText,
    address: modelLinks.printAgain(modelId),
    key,
    problem: null,
    contents,
  };
}

/** False for a text that is damaged in the browser's storage. */
function isKeptPrintSave(value: unknown): boolean {
  const { request, shown } = value as Partial<KeptPrintSave>;

  return (
    (request?.action === 'add' || request?.action === 'figures') &&
    typeof request.body?.wish === 'object' &&
    Array.isArray(shown?.answer?.plates) &&
    typeof shown.choices?.spools === 'object' &&
    typeof shown.started?.spools === 'object'
  );
}
