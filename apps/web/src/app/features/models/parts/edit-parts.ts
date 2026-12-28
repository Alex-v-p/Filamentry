/** "Edit parts" (D10, Q24.28): the table of the import, saved all together. */
import { Component, computed, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { RequestKey } from '../../../core/api/idempotency';
import { ApiProblem } from '../../../core/api/problem';
import { Button } from '../../../shared/ui/button/button';
import { Note } from '../../../shared/ui/feedback';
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
import type { Part } from './part-words';

export interface EditPartsData {
  modelId: string;

  parts: readonly Part[];
}

@Component({
  selector: 'app-edit-parts',
  imports: [Button, Note, PartTable, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame [unsaved]="isChanged() ? 'Your changes to the parts aren’t saved.' : null">
      <div class="col g12">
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

        <app-part-table [rows]="rows()" [menu]="rowMenu" (changed)="change($event)" />

        @for (gone of leaving(); track gone.id) {
          <p class="row g8 wrap s m">
            <span class="grow">{{ gone.text }}</span>

            <button appButton small (click)="keep(gone.id)">Keep it</button>
          </p>
        }

        @if (problem(); as message) {
          <p class="err-t" role="alert">{{ message }}</p>
        }
      </div>

      <button surfaceOther appButton (click)="surface.requestClose()">Cancel</button>

      <button
        surfaceMain
        appButton
        kind="primary"
        busyText="Saving"
        [saving]="surface.saving()"
        (click)="save()"
      >
        Save parts
      </button>
    </app-surface-frame>
  `,
})
class EditParts {
  protected readonly surface = injectSurface<EditPartsData, Done>();

  private readonly api = inject(ApiClient);

  private readonly key = new RequestKey();

  /** As the server had them when they were last read. */
  private readonly parts = signal<readonly PartNow[]>(this.surface.data.parts);

  private readonly edits = signal<PartEdit[]>(this.parts().map((part) => editOf(part)));

  /** What each merge added to its target, by the merged part, to take it off again. */
  private added = new Map<string, number>();

  protected readonly problem = signal<string | null>(null);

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

  protected async save(): Promise<void> {
    const isValid = this.staying().every(
      (edit) => edit.name?.trim() && edit.quantity >= 1 && edit.quantity <= 999,
    );

    if (!isValid) {
      this.problem.set('Every part needs a name and a number from 1 to 999. Nothing was saved.');
      return;
    }

    const body = { parts: this.edits() };

    this.problem.set(null);
    this.surface.setSaving(true);

    try {
      const done = await firstValueFrom(
        this.api.put('/api/v1/catalogue/models/{model_id}/parts', {
          path: { model_id: this.surface.data.modelId },
          body,
          idempotencyKey: this.key.keyFor(body),
        }),
      );

      this.surface.setSaving(false);
      this.surface.close(done);
    } catch (error) {
      const refused = ApiProblem.from(error);

      // The same key again tells the server it is the same save.
      if (!refused.isConnectionProblem) {
        this.key.reset();
      }

      if (refused.code === 'changed_elsewhere') {
        await this.takeOverChanges();
        this.surface.setSaving(false);

        return;
      }

      this.surface.setSaving(false);
      this.problem.set(
        refused.isConnectionProblem
          ? 'No answer. It may have worked. Save parts again to find out.'
          : `The parts aren’t saved. ${refused.detail}`,
      );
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
      this.problem.set(
        'The parts aren’t saved. They changed on another device, and those changes didn’t load. ' +
          'What you typed is still here. Save parts again to retry.',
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
): Promise<Done | undefined> {
  return surfaces.open<EditParts, EditPartsData, Done>(EditParts, {
    kind: 'drawer',
    title: 'Edit parts',
    width: 720,
    origin,
    data,
  }).closed;
}
