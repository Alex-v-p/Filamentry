/** "Edit parts" (D10, Q24.28): the table of the import, saved all together. */
import { Component, computed, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { firstValueFrom, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { ApiProblem } from '../../../core/api/problem';
import { KeptSave, keptProblem } from '../../../core/saves/kept-save';
import { PendingSaves } from '../../../core/saves/pending-saves';
import type { SaveEnd, TrackedSave } from '../../../core/saves/tracked-save';
import { Button } from '../../../shared/ui/button/button';
import { Note } from '../../../shared/ui/feedback';
import {
  SubmitFeedback,
  SubmitFeedbackDirective,
  SubmitIssue,
  SubmitSummary,
} from '../../../shared/ui/forms';
import {
  MenuEntry,
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import type { Done } from '../data/model-saves';
import { type PartEdit, type PartNow, editOf, rebase } from './part-changes';
import { PartRowChange, PartTable, PartTableRow } from './part-table';
import { nameKey, type Part } from './part-words';

export const EDIT_PARTS_FRAGMENT = 'edit-parts';

export interface EditPartsData {
  modelId: string;

  parts: readonly Part[];

  savedLater?: (result: Done | null) => void;
}

interface PartsDraft {
  parts: readonly PartNow[];
  edits: PartEdit[];
  added: [string, number][];
}

function isPartsDraft(value: unknown): value is PartsDraft {
  const draft = value as Partial<PartsDraft> | null;
  return (
    !!draft &&
    Array.isArray(draft.parts) &&
    Array.isArray(draft.edits) &&
    Array.isArray(draft.added)
  );
}

@Component({
  selector: 'app-edit-parts',
  imports: [
    Button,
    Note,
    PartTable,
    SubmitFeedbackDirective,
    SubmitSummary,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
  ],
  template: `
    <app-surface-frame [unsaved]="isChanged() ? 'Your changes to the parts aren’t saved.' : null">
      <div
        class="col g12"
        [appSubmitFeedback]="feedback"
        [attr.inert]="surface.saving() || feedback.waiting() ? '' : null"
      >
        @if (changes(); as lines) {
          <app-note
            kind="warn"
            heading="The parts changed on another device"
            body="Nothing is saved yet. What you typed is still here. Check it, then save again."
          />

          <ul class="col g4">
            @for (line of lines; track $index) {
              <li class="s wrap-anywhere">{{ line }}</li>
            }
          </ul>
        }

        <app-part-table [rows]="rows()" [menu]="rowMenu" sharedErrors (changed)="change($event)" />

        @for (gone of leaving(); track gone.id) {
          <p class="row g8 wrap s m">
            <span class="grow">{{ gone.text }}</span>

            <button appButton small (click)="keep(gone.id)">Keep it</button>
          </p>
        }
      </div>

      <app-submit-summary surfaceNote [feedback]="feedback" />

      <button surfaceOther appButton (click)="surface.requestClose()">Cancel</button>

      <button
        surfaceMain
        appButton
        kind="primary"
        busyText="Saving"
        [saving]="surface.saving()"
        (click)="feedback.submit()"
      >
        Save parts
      </button>
    </app-surface-frame>
  `,
})
class EditParts {
  protected readonly surface = injectSurface<EditPartsData, Done | null>();

  private readonly api = inject(ApiClient);

  private readonly pending = inject(PendingSaves);

  private readonly router = inject(Router);

  private readonly draftId = `edit-parts-${this.surface.data.modelId}`;

  private readonly kept = this.pending.take<PartsDraft, Done | null>(this.draftId, isPartsDraft);

  private handedOff = false;

  private readonly current = signal<TrackedSave<Done | null> | null>(null);

  /** As the server had them when they were last read. */
  private readonly parts = signal<readonly PartNow[]>(
    this.kept?.contents.parts ?? this.surface.data.parts,
  );

  private readonly edits = signal<PartEdit[]>(
    this.kept?.contents.edits ?? this.parts().map((part) => editOf(part)),
  );

  /** What each merge added to its target, by the merged part, to take it off again. */
  private added = new Map(this.kept?.contents.added);

  /** What another device changed since the form opened. */
  protected readonly changes = signal<string[] | null>(null);

  protected readonly isChanged = computed(
    () => JSON.stringify(this.edits()) !== JSON.stringify(this.parts().map((part) => editOf(part))),
  );

  protected readonly rows = computed<PartTableRow[]>(() =>
    this.staying().map((edit) => ({
      key: edit.id!,
      name: edit.name ?? '',
      // Null only while the field holds no number.
      quantity: edit.quantity || null,
      kind: edit.kind,
      notes: [],
    })),
  );

  protected readonly leaving = computed(() =>
    this.edits()
      .filter((edit) => edit.is_removed || edit.merge_into_id)
      .map((edit) => {
        const name = this.nameOf(edit.id!);
        const text = edit.merge_into_id
          ? `${name} is merged into ${this.nameOf(edit.merge_into_id)}.`
          : `${name} is removed.`;

        return { id: edit.id!, text };
      }),
  );

  private readonly staying = computed(() =>
    this.edits().filter((edit) => !edit.is_removed && !edit.merge_into_id),
  );

  protected readonly feedback = new SubmitFeedback({
    validate: () => this.validate(),
    rows: () => ({ parts: this.edits().map((edit) => edit.id!) }),
    revision: this.edits,
    noAnswer: () => this.current()?.isWaiting() ?? false,
    checkAgain: async () => {
      const save = this.current();
      if (save) {
        await this.pending.lookUp(save);
      }
    },
    unchanged: () => !this.isChanged(),
    finish: () => this.surface.close(),
    submit: () => this.save(),
  });

  protected readonly rowMenu = (partId: string): MenuEntry[] => {
    const others = this.staying().filter((edit) => edit.id !== partId);
    const isTarget = this.edits().some((edit) => edit.merge_into_id === partId);
    const reason =
      others.length === 0
        ? 'A model keeps at least one part'
        : isTarget
          ? 'Another part is merged into this one'
          : undefined;

    return [
      ...others.map((other) => ({
        text: `Merge into ${other.name}`,
        unavailable: isTarget
          ? 'Another part is merged into this one'
          : this.mergeRefusal(partId, other),
        run: () => this.merge(partId, other.id!),
      })),
      {
        text: 'Remove part',
        unavailable: isTarget ? 'Another part is merged into this one' : reason,
        run: () => this.edit(partId, { is_removed: true }),
      },
    ];
  };

  constructor() {
    if (this.kept?.save) {
      this.current.set(this.kept.save);
      this.follow(this.kept.save);
    } else if (this.kept?.problem) {
      this.feedback.refuse(this.kept.problem);
      this.feedback.present(false);
    }

    void this.surface.closed.then(() => {
      if (this.handedOff) {
        return;
      }
      const save = this.current();
      if (save && !save.hasEnded && !save.isForgotten) {
        this.current.set(null);
        this.keepOnClose(save, null);
      } else {
        this.pending.forgetOverReload(this.draftId);
      }
    });
  }

  protected change({ key, change }: PartRowChange): void {
    this.edit(key, {
      ...(change.name !== undefined && { name: change.name }),
      ...(change.kind !== undefined && { kind: change.kind }),
      ...(change.quantity !== undefined && { quantity: change.quantity ?? 0 }),
    });
  }

  protected keep(partId: string): void {
    const intoId = this.edits().find((edit) => edit.id === partId)?.merge_into_id;
    const into = this.edits().find((edit) => edit.id === intoId);

    // 0 is an empty field, which stays empty.
    if (into?.quantity) {
      const quantity = Math.max(1, into.quantity - this.added.get(partId)!);

      this.edit(into.id!, { quantity });
    }

    this.edit(partId, { is_removed: false, merge_into_id: null });
  }

  private validate(): SubmitIssue[] {
    const firstNames = new Map<string, string>();

    return this.staying().flatMap((edit, index) => {
      const name = edit.name?.trim();
      const label = name || `Part ${index + 1}`;
      const issues: SubmitIssue[] = [];
      const nameField = `parts.${edit.id}.name`;

      if (!name) {
        issues.push({ field: nameField, message: `${label} needs a name.` });
      } else {
        const key = nameKey(name);
        const first = firstNames.get(key);
        if (first) {
          issues.push({ field: nameField, message: `There is already a part called ${first}.` });
        } else {
          firstNames.set(key, name);
        }
      }
      if (!Number.isInteger(edit.quantity) || edit.quantity < 1 || edit.quantity > 999) {
        issues.push({
          field: `parts.${edit.id}.quantity`,
          message: `${label} needs a number from 1 to 999.`,
        });
      }
      return issues;
    });
  }

  private async save(): Promise<void> {
    const body = { parts: this.edits() };

    this.surface.setSaving(true);
    const save = this.pending.startQuick<typeof body, Done | null>(
      body,
      (body, idempotencyKey) =>
        this.api.put('/api/v1/catalogue/models/{model_id}/parts', {
          path: { model_id: this.surface.data.modelId },
          body,
          idempotencyKey,
        }),
      (result) => {
        const id = result?.['id'];
        const eventId = result?.['event_id'];

        return of(
          typeof id === 'string'
            ? { id, event_id: typeof eventId === 'string' ? eventId : null }
            : null,
        );
      },
    );
    this.current.set(save);
    this.pending.keepOverReload(this.keptSave(save));
    const end = await save.send();

    this.surface.setSaving(false);
    if (end) {
      await this.finish(save, end);
    } else {
      this.follow(save);
    }
  }

  private follow(save: TrackedSave<Done | null>): void {
    void save.ended.then(async (outcome) => {
      if (this.current() !== save) {
        return;
      }
      await this.finish(save, outcome);
      if (this.surface.isOpen() && !this.feedback.busy()) {
        this.feedback.present(false);
      }
    });
  }

  private keptSave(
    save: TrackedSave<Done | null>,
    problem: ApiProblem | null = null,
  ): KeptSave & { contents: PartsDraft } {
    return {
      id: this.draftId,
      key: save.key,
      name: 'the parts',
      title: 'Edit parts',
      about: 'Parts',
      doing: 'saving the parts',
      savedText: 'Parts saved',
      address: `${this.router.url.split('#')[0]}#${EDIT_PARTS_FRAGMENT}`,
      item: { noun: 'model', id: this.surface.data.modelId },
      contents: { parts: this.parts(), edits: this.edits(), added: [...this.added] },
      problem: problem && keptProblem(problem),
    };
  }

  private keepOnClose(save: TrackedSave<Done | null>, problem: ApiProblem | null): void {
    this.handedOff = true;
    const kept = this.keptSave(save, problem);
    const { id, name, title, about, contents, item } = kept;
    this.pending.keep({
      id,
      name,
      title,
      about,
      contents,
      item,
      kept,
      problem,
      save: problem ? null : save,
      reopen: () => void this.router.navigateByUrl(kept.address),
      saved: (result) => this.surface.data.savedLater?.(result),
      released: () => undefined,
    });
  }

  private async finish(save: TrackedSave<Done | null>, end: SaveEnd<Done | null>): Promise<void> {
    this.current.set(null);
    if (!this.surface.isOpen() && (end.kind === 'refused' || end.kind === 'closed')) {
      this.keepOnClose(save, end.problem);
      return;
    }
    this.pending.forgetOverReload(this.draftId);
    if (end.kind === 'done') {
      if (this.surface.isOpen()) {
        this.surface.close(end.saved);
      } else {
        this.surface.data.savedLater?.(end.saved);
      }
    } else if (end.kind === 'removed') {
      this.surface.close();
    } else if (end.problem.code === 'changed_elsewhere') {
      await this.takeOverChanges();
    } else {
      this.feedback.refuse(end.problem);
    }
  }

  /** The next save is made with these versions, after the owner saw what changed. */
  private async takeOverChanges(): Promise<void> {
    try {
      const { parts } = await firstValueFrom(
        this.api.get('/api/v1/library/models/{model_id}', {
          path: { model_id: this.surface.data.modelId },
        }),
      );
      const rebased = rebase(this.parts(), this.edits(), this.added, parts);

      this.parts.set(parts);
      this.edits.set(rebased.edits);
      this.added = rebased.added;
      this.changes.set(rebased.changes);
    } catch {
      this.feedback.refuse(
        new ApiProblem({
          kind: 'problem',
          status: 409,
          code: 'changed_elsewhere',
          detail: 'The parts changed on another device and those changes didn’t load. Try again.',
        }),
      );
    }
  }

  private mergeRefusal(partId: string, into: PartEdit): string | undefined {
    const quantity = this.edits().find((edit) => edit.id === partId)!.quantity;

    if (!quantity || !into.quantity) {
      return 'Give both parts a number first';
    }

    return quantity + into.quantity > 999 ? 'Together that is more than 999' : undefined;
  }

  /** The server takes the number of the target row, so the two are added up here (D10). */
  private merge(partId: string, intoId: string): void {
    const quantity = this.edits().find((edit) => edit.id === partId)!.quantity;
    const into = this.edits().find((edit) => edit.id === intoId)!;

    this.added.set(partId, quantity);
    this.edit(intoId, { quantity: into.quantity + quantity });
    this.edit(partId, { merge_into_id: intoId });
  }

  private edit(partId: string, change: Partial<PartEdit>): void {
    this.edits.update((edits) =>
      edits.map((edit) => (edit.id === partId ? { ...edit, ...change } : edit)),
    );
  }

  private nameOf(partId: string): string {
    return this.edits().find((edit) => edit.id === partId)?.name ?? 'This part';
  }
}

export function openEditParts(
  surfaces: Surfaces,
  data: EditPartsData,
  origin: HTMLElement,
): Promise<Done | null | undefined> {
  return surfaces.open<EditParts, EditPartsData, Done | null>(EditParts, {
    kind: 'drawer',
    title: 'Edit parts',
    width: 720,
    origin,
    data,
  }).closed;
}
