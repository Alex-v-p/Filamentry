/** `/add/:importId/parts`: "Are these the parts?" (D10, Q2). Every change goes into the draft. */
import { Component, DOCUMENT, computed, inject, input, linkedSignal } from '@angular/core';
import { Router, RouterLink } from '@angular/router';

import { Button } from '../../../shared/ui/button/button';
import { MenuEntry, Surfaces } from '../../../shared/ui/surface';
import { askQuestion } from '../../models/states/question-dialog';
import { PartRowChange, PartTable, PartTableRow } from '../../models/parts/part-table';
import { countWords } from '../../models/parts/part-words';
import { DraftNotes } from './draft-notes';
import {
  DraftPart,
  Proposal,
  areSavable,
  canBeSamePart,
  canKeepSeparate,
  mergedParts,
  partKey,
  proposedParts,
  separatedParts,
} from './draft-parts';
import { injectImportDraft } from './import-draft';

@Component({
  selector: 'app-import-parts-page',
  imports: [Button, DraftNotes, PartTable, RouterLink],
  host: { class: 'col g20' },
  template: `
    @let item = store()?.detail();

    @if (!item) {
      @if (store()?.problem(); as problem) {
        <p role="alert">This file didn’t load. {{ problem.detail }}</p>

        <button appButton class="self-start" (click)="store()!.load()">Try again</button>
      } @else {
        <p class="s m" role="status">Loading</p>
      }
    } @else if (item.status === 'added' || item.status === 'discarded' || proposals().length < 2) {
      <h1 class="t1" data-page-title>There are no parts to check</h1>

      <a class="btn self-start" [routerLink]="['/add', item.id]">Go back to the file</a>
    } @else {
      <div class="col g4">
        <h1 class="t1" data-page-title>Are these the parts?</h1>

        <p class="s m [overflow-wrap:anywhere]">{{ item.file_name }}</p>
      </div>

      <app-draft-notes [store]="store()!" />

      @if (suggestion()) {
        <p class="m">{{ suggestion() }}</p>
      }

      <app-part-table [rows]="rows()" [menu]="rowMenu" (changed)="change($event)" />

      @if (isTried() && !isSavable()) {
        <p class="err-t" role="alert">
          Give every part a name of its own and a number from 1 to 999.
        </p>
      }

      <div class="row wrap g8">
        <a class="btn" [routerLink]="['/add', item.id]">Back</a>

        <button appButton (click)="asOnePart()">Treat the whole file as one part</button>

        <button appButton kind="primary" (click)="next()">Next: name it</button>
      </div>
    }
  `,
})
export class PartsPage {
  /** From the address. */
  readonly importId = input.required<string>();

  private readonly router = inject(Router);

  private readonly surfaces = inject(Surfaces);

  private readonly document = inject(DOCUMENT);

  protected readonly store = injectImportDraft(this.importId);

  protected readonly proposals = computed<readonly Proposal[]>(
    () => this.store()?.detail()?.review?.parts ?? [],
  );

  /** The rows as typed, also while one can't be saved yet. A settled conflict starts them anew. */
  private readonly typed = linkedSignal<number, DraftPart[] | null>({
    source: () => this.store()?.conflicts().length ?? 0,
    computation: () => null,
  });

  protected readonly isTried = linkedSignal(() => {
    this.importId();

    return false;
  });

  private readonly parts = computed<DraftPart[]>(() => {
    const saved = this.store()?.draft().parts;

    return this.typed() ?? (saved?.length ? saved : proposedParts(this.proposals()));
  });

  protected readonly isSavable = computed(() => areSavable(this.parts()));

  /** Once the parts are saved, the purposes are the owner's own. */
  private readonly isUntouched = computed(
    () => !this.typed() && !this.store()?.draft().parts?.length,
  );

  protected readonly suggestion = computed(() => {
    const count = this.proposals().filter((proposal) => proposal.kind_from).length;

    if (!this.isUntouched() || count === 0) {
      return '';
    }

    return count === 1
      ? 'Filamentry suggests a purpose for 1 part, from its name. Check it before you save.'
      : `Filamentry suggests a purpose for ${count} parts, from their names. Check them before you save.`;
  });

  protected readonly rows = computed<PartTableRow[]>(() =>
    this.parts().map((part) => ({
      key: partKey(part),
      name: part.name,
      quantity: part.quantity ?? null,
      kind: part.kind ?? 'needed',
      notes: this.notesOf(part),
    })),
  );

  protected readonly rowMenu = (key: string): MenuEntry[] => {
    const parts = this.parts();
    const part = parts.find((one) => partKey(one) === key)!;
    const merges = parts
      .filter((other) => other !== part)
      .map((other) => ({
        text: `Same part as ${other.name}`,
        unavailable: canBeSamePart(part, other, this.proposals())
          ? undefined
          : 'These parts have different shapes',
        run: () => this.save(mergedParts(this.parts(), key, partKey(other))),
      }));

    if (!canKeepSeparate(part, this.proposals())) {
      return merges;
    }

    return [
      {
        text: 'Keep separate',
        run: () => this.save(separatedParts(this.parts(), key)),
      },
      ...merges,
    ];
  };

  protected change({ key, change }: PartRowChange): void {
    this.save(this.parts().map((part) => (partKey(part) === key ? { ...part, ...change } : part)));
  }

  /** The saved parts stay in the draft, so that Back brings them back with their names (Q16.10). */
  protected async asOnePart(): Promise<void> {
    const isSure = await askQuestion(
      this.surfaces,
      {
        title: 'Treat the whole file as one part?',
        text: `You then can’t follow its ${this.parts().length} parts one by one. Back brings them back until you add the file.`,
        keep: 'Cancel',
        confirm: 'Treat as one part',
      },
      this.document.activeElement as HTMLElement,
    );

    if (isSure) {
      this.store()?.change({ one_part: true }, true);
      void this.toNaming();
    }
  }

  protected next(): void {
    this.isTried.set(true);

    if (this.isSavable()) {
      this.store()?.change({ parts: this.parts(), one_part: false }, true);
      void this.toNaming();
    }
  }

  private save(parts: DraftPart[]): void {
    this.typed.set(parts);

    if (areSavable(parts)) {
      this.store()?.change({ parts, one_part: false });
    }
  }

  private async toNaming(): Promise<void> {
    if (await this.store()?.flush()) {
      await this.router.navigate(['/add', this.importId(), 'details']);
    }
  }

  private notesOf(part: DraftPart): string[] {
    const proposal = this.proposals().find(
      (one) => one.object_keys.join('|') === part.object_keys.join('|'),
    );
    const notes: string[] = [];

    if (canKeepSeparate(part, this.proposals())) {
      notes.push(`${countWords(part.object_keys.length, 'piece')} in this file`);
    }

    if (proposal?.reasons.some((reason) => reason.code === 'different_names')) {
      notes.push('One shape under several names. Are these the same part?');
    }

    if (proposal?.reasons.some((reason) => reason.code === 'name_has_other_shape')) {
      notes.push('Another shape has this name too.');
    }

    if (proposal?.kind_from && this.isUntouched()) {
      notes.push(
        proposal.kind_from === 'part_name' ? 'From its name' : 'From the name of its plate',
      );
    }

    return notes;
  }
}
