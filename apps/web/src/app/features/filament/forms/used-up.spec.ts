import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { SaveActions, SaveAction } from '../../../core/saves/save-actions';
import type { ObstacleOut, SpoolRef } from '../data/filament-types';
import { FilamentStore } from '../data/filament-store';
import { UsedUp, usedUpReason, usedUpText } from './used-up';

function spool(label: string): SpoolRef {
  return {
    id: label,
    code: null,
    label,
    material: 'PETG',
    colour_name: 'Black',
    colour_hex: null,
    derived_colour_name: null,
    is_demo: false,
  };
}

describe('used up', () => {
  it('gives each obstacle its own reason', () => {
    const reason = (obstacle: ObstacleOut['obstacle']) =>
      usedUpReason({ obstacle, attempt_id: null, print_label: 'Desk hook' });

    expect(reason('print_running')).toBe('It’s printing now.');
    expect(reason('print_not_confirmed')).toBe('Confirm Desk hook first.');
    expect(reason('grams_unknown')).toContain('How much Desk hook used is unknown.');
    expect(reason('open_reservations')).toContain('Make a plan without it first.');
  });

  it('names the grams and the plate of a reservation', () => {
    const obstacle = {
      obstacle: 'open_reservations' as const,
      attempt_id: null,
      print_label: null,
      reserved_g: '150',
      plates: ['plate 06'],
    };

    expect(usedUpReason(obstacle)).toBe(
      '150 g is reserved for plate 06. Make a plan without it first.',
    );
  });

  it('names the slot that was emptied, and counts several spools', () => {
    const left = { slot_kind: 'feeder' as const, channel: 4 };
    const result = { event_id: 'e1', spools: [{ spool: spool('Black D'), net_g: null, left }] };

    expect(usedUpText([spool('Black D')], result)).toBe('Black D is used up, slot 4 is empty');
    expect(usedUpText([spool('A'), spool('B'), spool('C')], null)).toBe('3 spools are used up');
  });

  it('marks several spools in one request and resolves once saved', async () => {
    const sent: unknown[] = [];
    const api = {
      post: (_url: string, options: { body: unknown }) => {
        sent.push(options.body);

        return of({ event_id: 'e1', spools: [] });
      },
    };
    const saveActions = {
      run: async (action: SaveAction<unknown>) => {
        action.send('key').subscribe((result) => action.done(result));
      },
    };

    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        { provide: ApiClient, useValue: api },
        { provide: SaveActions, useValue: saveActions },
        { provide: FilamentStore, useValue: { reload: () => undefined } },
      ],
    });

    const saved = await TestBed.inject(UsedUp).mark([spool('A'), spool('B')]);

    expect(saved).toBe(true);
    expect(sent).toEqual([{ spool_ids: ['A', 'B'] }]);
  });
});
