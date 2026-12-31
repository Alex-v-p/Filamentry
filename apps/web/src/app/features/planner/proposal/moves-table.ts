import { Component, input } from '@angular/core';

import type { components } from '../../../core/api/generated/api';
import { plateName, spoolName, whenText, SpoolInPlan } from './words';

type Move = components['schemas']['MoveView'];

/** "What moves" (board K10). */
@Component({
  selector: 'app-moves-table',
  host: { class: 'block' },
  template: `
    <ul class="col g8">
      @for (move of moves(); track move.plate.run_id) {
        <li class="panel col g4 p-4">
          <p class="b">{{ name(move) }}</p>

          <p class="s">Place: {{ place(move.place_before) }} → {{ place(move.place_now) }}</p>

          <p class="s">
            Starts: {{ start(move.starts_before_at, move.place_before) }} →
            {{ start(move.starts_now_at, move.place_now) }}
          </p>

          @if (spools(move.spools_before) !== spools(move.spools_now)) {
            <p class="s">
              Spool: {{ spools(move.spools_before) || 'none' }} →
              {{ spools(move.spools_now) || 'none' }}
            </p>
          }
        </li>
      }
    </ul>
  `,
})
export class MovesTable {
  readonly moves = input.required<readonly Move[]>();

  /** The two plans are on two clocks, so their dates have the year. */
  readonly withYear = input(false);

  protected name(move: Move): string {
    return plateName(move.plate);
  }

  protected place(place: number | null): string {
    return place === null ? 'not planned' : String(place);
  }

  protected start(at: string | null, place: number | null): string {
    return place === null ? 'not planned' : whenText(at, this.withYear());
  }

  protected spools(spools: readonly SpoolInPlan[]): string {
    return spools.map(spoolName).join(', ');
  }
}
