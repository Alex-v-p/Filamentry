/**
 * What outlives the drawer: its choices while another form (weigh, add a spool, confirm) takes its
 * place, and a save of which the outcome isn't known yet.
 */
import { Injectable, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { Observable, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { randomId } from '../../../core/api/random-id';
import type { KeptSave } from '../../../core/saves/kept-save';
import { PendingSaves } from '../../../core/saves/pending-saves';
import type { SaveEnd, TrackedSave } from '../../../core/saves/tracked-save';
import { keepFocusNear } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { modelLinks } from '../data/model-links';
import { Choices, closingSentence } from './print-choices';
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
  | { action: 'figures'; body: { wish: PrintWish; figures_basis: string } }
  | FigureDecision;

export type FigureDecision =
  | { action: 'confirm'; estimateId: string; body: components['schemas']['ConfirmFiguresIn'] }
  | { action: 'use'; estimateId: string };

/** What was on screen when it was sent, to show the same when the drawer is opened again. */
export type Shown = Kept & { answer: PrintAgain };

/** From the moment the save is sent until its outcome is known. */
export interface UnsettledSave<Snapshot = Shown> {
  action: PrintRequest['action'];

  plateId?: string;

  /** It holds the key, and `PendingSaves` looks it up. */
  save: TrackedSave<unknown>;

  shown: Snapshot;

  /** Says how it ended. The newest drawer that shows it sets this. */
  tell: (end: SaveEnd<unknown>) => boolean;

  /** What `tell` answered: whether all that was asked is saved. */
  outcome: Promise<boolean>;
}

/** What a reload keeps of it, as text. */
interface KeptPrintSave<Snapshot = Shown> {
  request: PrintRequest;

  plateId?: string;

  shown: Snapshot;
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
  confirm: {
    name: 'the estimate confirmation',
    title: 'Estimate confirmation',
    doing: 'confirming the estimate',
    savedText: 'Estimate confirmed',
    notSaved: 'The estimate isn’t confirmed.',
  },
  use: {
    name: 'the choice of figures',
    title: 'Choice of figures',
    doing: 'choosing the figures to use',
    savedText: 'These figures are in use',
    notSaved: 'These figures aren’t in use.',
  },
} as const;

export function figureDecisionText(action: FigureDecision['action']) {
  return TEXTS[action];
}

@Injectable({ providedIn: 'root' })
export class PrintMemory {
  private readonly api = inject(ApiClient);

  private readonly pending = inject(PendingSaves);

  private readonly toasts = inject(Toasts);

  private readonly router = inject(Router);

  private readonly timesStored = signal(0);

  /** Rises when a drawer has stored something that the model page shows. */
  readonly stored = this.timesStored.asReadonly();

  /** Rises once, when the saves from before a reload are back. */
  readonly restored = this.pending.restored;

  private readonly kept = new Map<string, Kept>();

  private readonly unsettled = signal(new Map<string, UnsettledSave<Shown | null>>());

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
    return this.track(keptId(modelId), modelId, key, kept, tell);
  }

  private track<Snapshot extends Shown | null>(
    id: string,
    modelId: string,
    key: string,
    kept: KeptPrintSave<Snapshot>,
    tell: UnsettledSave['tell'],
  ): UnsettledSave<Snapshot> {
    // It also looks the result up by the key, until it knows.
    const save = this.pending.start<unknown>({ key, ...this.optionsOf(modelId, kept.request) });

    this.pending.keepOverReload(textOf(id, modelId, key, kept));

    return this.hold(id, {
      action: kept.request.action,
      plateId: kept.plateId,
      save,
      shown: kept.shown,
      tell,
    });
  }

  private hold<Snapshot extends Shown | null>(
    id: string,
    sent: Omit<UnsettledSave<Snapshot>, 'outcome'>,
  ): UnsettledSave<Snapshot> {
    const held = sent as UnsettledSave<Snapshot>;

    held.outcome = held.save.ended.then((end) => {
      this.unsettled.update((saves) => {
        const remaining = new Map(saves);

        remaining.delete(id);

        return remaining;
      });
      this.pending.forgetOverReload(id);

      return held.tell(end);
    });
    this.unsettled.update((saves) => new Map(saves).set(id, held));

    return held;
  }

  unsettledOf(modelId: string): UnsettledSave | null {
    const held = this.active(keptId(modelId));

    // Only the drawer uses this ID, and its snapshot always holds the drawer's choices.
    return held ? (held as UnsettledSave) : this.takeFromBeforeReload(modelId);
  }

  private active(id: string): UnsettledSave<Shown | null> | null {
    const held = this.unsettled().get(id);

    return held && !held.save.isForgotten ? held : null;
  }

  /** `PendingSaves` looks it up since the reload; from now on the drawer speaks for it. */
  private takeFromBeforeReload(modelId: string): UnsettledSave | null {
    const id = keptId(modelId);
    const form = this.pending.take<KeptPrintSave, unknown>(id, isKeptPrintSave);

    if (!form) {
      return null;
    }

    const { request, shown } = form.contents;

    // Known by now not to be stored: what was chosen is there again, to send anew.
    if (!form.save) {
      const problem = `${TEXTS[request.action].notSaved} ${form.problem?.detail ?? ''}`.trim();

      this.pending.forgetOverReload(id);
      this.keep(modelId, { ...shown, problem });

      return null;
    }

    form.save.equip(this.optionsOf(modelId, request));

    // The drawer that asks for it sets its own `tell` at once.
    return this.hold(id, {
      action: request.action,
      plateId:
        form.contents.plateId ??
        (isDecision(request)
          ? shown.answer.plates.find(
              (plate) => plate.figures?.summary.estimate_id === request.estimateId,
            )?.plate_id ?? undefined
          : undefined),
      save: form.save,
      shown,
      tell: (end) => this.reportClosedDrawer(modelId, request.action, end, shown),
    });
  }

  isPlateSaving(plateId: string): boolean {
    return (
      !!this.active(plateSaveId(plateId)) ||
      [...this.unsettled().values()].some(
        (held) => held.plateId === plateId && !held.save.isForgotten,
      )
    );
  }

  savePlateDecision(
    modelId: string,
    plateId: string,
    request: FigureDecision,
    changed: () => void,
    control?: HTMLElement,
  ): void {
    const id = plateSaveId(plateId);

    this.resumePlateDecision(modelId, plateId, changed);

    if (this.isPlateSaving(plateId)) {
      return;
    }

    if (control && control.ownerDocument.activeElement === control) {
      keepFocusNear(control);
    }

    const held = this.track(id, modelId, randomId(), { request, shown: null }, () => false);
    const withoutAnswer = this.reportPlateDecision(
      held,
      modelId,
      plateId,
      request,
      changed,
      control,
    );

    void held.save.send().then((end) => {
      if (!end && held.save.isWaiting()) {
        withoutAnswer();
      }
    });
  }

  resumePlateDecision(modelId: string, plateId: string, changed: () => void): void {
    const id = plateSaveId(plateId);

    // The drawer can have started the decision before the Details page or a reload.
    this.unsettledOf(modelId);

    if (this.isPlateSaving(plateId)) {
      return;
    }

    const form = this.pending.take<KeptPrintSave<null>, unknown>(id, isKeptPlateSave);

    if (!form) {
      return;
    }

    const { request } = form.contents;

    if (!isDecision(request)) {
      return;
    }

    const save = form.save ?? form.restoredSave;

    if (!save) {
      return;
    }

    const held = this.hold(id, { action: request.action, save, shown: null, tell: () => false });

    const withoutAnswer = this.reportPlateDecision(held, modelId, plateId, request, changed);

    if (save.isWaiting()) {
      withoutAnswer();
    }
  }

  reportClosedDrawer(
    modelId: string,
    action: PrintRequest['action'],
    end: SaveEnd<unknown>,
    shown: Shown,
  ): boolean {
    const { savedText, notSaved } = TEXTS[action];
    const problem = end.kind === 'refused' || end.kind === 'closed' ? end.problem : null;
    const changed = closingSentence(shown.choices, shown.started, {
      revision: shown.answer.revision.label,
      spool: null,
    });
    const isDecision = action === 'confirm' || action === 'use';
    const reopen = !!problem || (isDecision && !!changed);
    const openAgain = () => void this.router.navigateByUrl(modelLinks.printAgain(modelId));

    if (reopen) {
      this.pending.keep({
        id: printDraftId(modelId),
        name: 'your choices for Print again',
        title: 'Print again',
        about: 'Print again',
        contents: { ...shown, problem: problem?.detail },
        save: null,
        problem,
        reopen: openAgain,
        saved: () => undefined,
        released: () => undefined,
      });
    }

    const options = reopen
      ? { action: { label: 'Open again', run: openAgain } }
      : undefined;

    if (problem) {
      this.toasts.error(`${notSaved} ${problem.detail}`, options);
      return false;
    }

    this.noteStored();
    this.toasts.success(savedText, options);

    return true;
  }

  private reportPlateDecision(
    held: UnsettledSave<null>,
    modelId: string,
    plateId: string,
    request: FigureDecision,
    changed: () => void,
    control?: HTMLElement,
  ): () => void {
    const { doing, savedText, notSaved } = TEXTS[request.action];
    let toastId: number | null = null;

    held.tell = (end) => {
      if (end.kind === 'refused' || end.kind === 'closed') {
        this.toasts.error(`${notSaved} ${end.problem.detail}`, {
          action: {
            label: 'Try again',
            run: () => this.savePlateDecision(modelId, plateId, request, changed, control),
          },
          about: control,
          subject: plateSaveId(plateId),
          inPlaceOf: toastId,
        });

        return false;
      }

      this.noteStored();
      this.toasts.worked(plateSaveId(plateId));
      this.toasts.success(savedText, { about: control, inPlaceOf: toastId });
      changed();

      return true;
    };

    return () => {
      toastId = this.toasts.noAnswer(`No answer about ${doing}. It may have worked.`, {
        action: {
          label: 'Check again',
          staysOpen: true,
          run: () => this.pending.lookUp(held.save),
        },
        about: control,
      });
    };
  }

  private optionsOf(modelId: string, request: PrintRequest) {
    if (isDecision(request)) {
      const path = { estimate_id: request.estimateId };

      return {
        send: (idempotencyKey: string): Observable<unknown> =>
          request.action === 'confirm'
            ? this.api.post('/api/v1/imports/figures/{estimate_id}/confirm', {
                path,
                body: request.body,
                idempotencyKey,
              })
            : this.api.post('/api/v1/imports/figures/{estimate_id}/use', { path, idempotencyKey }),
      };
    }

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
    const value =
      this.pending.take<Kept, unknown>(printDraftId(modelId))?.contents ??
      this.kept.get(modelId) ??
      null;

    this.kept.delete(modelId);

    return value;
  }
}

function keptId(modelId: string): string {
  return `print-again-${modelId}`;
}

function plateSaveId(plateId: string): string {
  return `plate-figures-${plateId}`;
}

function printDraftId(modelId: string): string {
  return `print-draft-${modelId}`;
}

function textOf(
  id: string,
  modelId: string,
  key: string,
  contents: KeptPrintSave<Shown | null>,
): KeptSave {
  const { name, title, doing, savedText } = TEXTS[contents.request.action];

  return {
    id,
    name,
    title,
    about: contents.shown ? 'Print again' : 'Estimate',
    doing,
    savedText,
    address: contents.shown ? modelLinks.printAgain(modelId) : modelLinks.model(modelId),
    key,
    problem: null,
    contents,
  };
}

/** False for a text that is damaged in the browser's storage. */
function isKeptPrintSave(value: unknown): boolean {
  const { request, shown } = value as Partial<KeptPrintSave>;

  return (
    isKeptRequest(request) &&
    Array.isArray(shown?.answer?.plates) &&
    typeof shown.choices?.spools === 'object' &&
    typeof shown.started?.spools === 'object'
  );
}

function isKeptPlateSave(value: unknown): boolean {
  const { request, shown } = value as Partial<KeptPrintSave<null>>;

  return shown === null && !!request && isDecision(request) && isKeptRequest(request);
}

function isDecision(request: PrintRequest): request is FigureDecision {
  return request.action === 'confirm' || request.action === 'use';
}

function isKeptRequest(request?: PrintRequest): boolean {
  switch (request?.action) {
    case 'add':
    case 'figures':
      return typeof request.body?.wish === 'object';
    case 'confirm':
      return (
        typeof request.estimateId === 'string' &&
        typeof request.body?.outcome_key === 'string' &&
        Array.isArray(request.body.also)
      );
    case 'use':
      return typeof request.estimateId === 'string';
    default:
      return false;
  }
}
