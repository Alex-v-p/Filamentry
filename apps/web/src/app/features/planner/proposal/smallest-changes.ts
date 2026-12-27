import { Component, inject, input, output, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { SaveActions } from '../../../core/saves/save-actions';
import { Connection } from '../../../core/shell/connection';
import { libraryLinks } from '../../library/data/library-links';
import { SmallestChange, changeEffect, changeLabel } from './words';

type DraftChange = components['schemas']['DraftUpdate']['changes'][number];

/**
 * The smallest changes that would help, each calculated by the server (D5, "Smallest changes").
 * The first is the main button. Taking one stores it in the draft and says `taken`, so that the
 * page calculates again. Nothing is reserved here.
 */
@Component({
  selector: 'app-smallest-changes',
  imports: [RouterLink],
  host: { class: 'col g12 empty:hidden' },
  template: `
    @for (change of changes(); track $index; let first = $first) {
      <div class="col g4">
        @if (change.changes.length) {
          <button
            type="button"
            class="btn self-start"
            [class.pri]="first"
            [disabled]="busy() || saving() || connection.isOffline()"
            (click)="take(change.changes)"
          >
            {{ label(change) }}
          </button>
        } @else if (linkOf(change); as link) {
          <a class="btn self-start" [class.pri]="first" [routerLink]="link">{{ label(change) }}</a>
        } @else {
          <p class="b">{{ label(change) }}</p>

          @if (change.kind === 'print_rest_first' && change.plates.length) {
            <button
              type="button"
              class="btn self-start"
              [class.pri]="first"
              [disabled]="busy() || saving() || connection.isOffline()"
              (click)="leaveForLater(change)"
            >
              {{ restLabel() }}
            </button>
          } @else if (change.kind === 'split_plate' && addFilesLink(); as link) {
            <a class="btn self-start" [class.pri]="first" [routerLink]="link">Add sliced files</a>
          }
        }

        <p class="s m">{{ effect(change) }}</p>
      </div>
    }
  `,
})
export class SmallestChanges {
  private readonly api = inject(ApiClient);

  private readonly saves = inject(SaveActions);

  protected readonly connection = inject(Connection);

  readonly changes = input.required<readonly SmallestChange[]>();

  /** A calculation is running. */
  readonly busy = input(false);

  /** The button that takes "Print the rest first": each page has its own words for it. */
  readonly restLabel = input('See this plan');

  readonly taken = output<void>();

  readonly saving = signal(false);

  protected readonly label = changeLabel;

  protected readonly effect = changeEffect;

  /** Where a change is done that isn't stored in the draft. */
  protected linkOf(change: SmallestChange): string | null {
    if (change.kind === 'add_spool') {
      return '/filament/add';
    }

    return change.kind === 'weigh_again' && change.spool
      ? `/filament/spools/${change.spool.spool_id}`
      : null;
  }

  /** Null until the page that takes files exists. */
  protected addFilesLink(): string | null {
    return libraryLinks.addModel;
  }

  /** The server sends no draft change for "Print the rest first": it names the plates. */
  protected leaveForLater(change: SmallestChange): void {
    this.take(
      change.plates.map((plate) => ({
        kind: 'left_out',
        run_id: plate.run_id,
        is_left_out: true,
      })),
    );
  }

  take(changes: DraftChange[]): void {
    this.saving.set(true);

    void this.saves.run({
      doing: 'changing what to print',
      notDone: 'The change isn’t saved.',
      send: (idempotencyKey) =>
        this.api.patch('/api/v1/planner/draft', { body: { changes }, idempotencyKey }),
      readStored: () => of(null),
      done: () => {
        this.saving.set(false);
        this.taken.emit();
      },
      refused: () => this.saving.set(false),
    });
  }
}
