import { Component, input, linkedSignal, output } from '@angular/core';

import type { components } from '../../../core/api/generated/api';
import type { ImportDraft } from '../data/import-types';

type Proposal = components['schemas']['PartProposalOut'];
type DraftPart = components['schemas']['DraftPartIn'];

/**
 * The parts of a file with two or more, with their names and numbers. A stand-in for the parts
 * step (D10, Q2): no purposes, and no moving objects between parts.
 */
@Component({
  selector: 'app-parts-block',
  host: { class: 'panel col g12 p-5' },
  template: `
    <h2 class="t2">{{ rows().length }} parts</h2>

    @for (part of rows(); track $index) {
      <div class="row g12">
        <label class="field grow">
          <span class="lab">Name of part {{ $index + 1 }}</span>

          <span class="input">
            <input
              type="text"
              maxlength="200"
              [value]="part.name"
              (input)="rename($index, $any($event.target).value)"
            />
          </span>
        </label>

        <span class="s m nw">{{ part.quantity }} needed</span>
      </div>
    }

    <div class="row wrap g8">
      <button type="button" class="btn" (click)="confirm()">
        {{ isConfirmed() ? 'Save these names' : 'These parts are right' }}
      </button>

      <button
        type="button"
        class="btn quiet"
        (click)="answered.emit({ parts: [], one_part: true })"
      >
        It is one part
      </button>
    </div>
  `,
})
export class PartsBlock {
  readonly proposals = input.required<readonly Proposal[]>();

  readonly confirmed = input<readonly DraftPart[]>([]);

  readonly answered = output<Pick<ImportDraft, 'parts' | 'one_part'>>();

  protected readonly rows = linkedSignal(() =>
    this.proposals().map((proposal) => ({
      name:
        this.confirmed().find((part) => part.object_keys[0] === proposal.object_keys[0])?.name ??
        proposal.name,
      quantity: proposal.quantity,
      proposal,
    })),
  );

  protected isConfirmed(): boolean {
    return this.confirmed().length > 0;
  }

  protected rename(index: number, name: string): void {
    this.rows.update((rows) => rows.map((row, at) => (at === index ? { ...row, name } : row)));
  }

  protected confirm(): void {
    const parts = this.rows().map(({ name, proposal }) => ({
      name: name.trim() || proposal.name,
      quantity: proposal.quantity,
      kind: proposal.kind,
      object_keys: proposal.object_keys,
      existing_part_id: proposal.existing_part_id,
    }));

    this.answered.emit({ parts, one_part: false });
  }
}
