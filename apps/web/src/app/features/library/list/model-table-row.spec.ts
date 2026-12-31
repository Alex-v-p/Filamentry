import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { provideRouter } from '@angular/router';

import { LibraryAddress } from '../data/library-address';
import { LibraryFacts } from '../data/library-facts';
import { facts, model } from '../data/library-testing';
import { ModelTableRow } from './model-table-row';

describe('the filament of a model in the list', () => {
  it('names the plate that is unknown and the pieces that aren’t counted', async () => {
    const grams = {
      known_g: '25.00',
      is_complete: false,
      unknown_plates: [{ plate_id: 'b', name: 'Plate 2', number: '2' }],
      pieces_not_counted: 1,
    };
    const state = facts();

    if (state.state === 'ready') {
      state.facts.filament = { state: 'ready', value: { grams } as never };
    }

    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideRouter([]),
        LibraryAddress,
        { provide: LibraryFacts, useValue: { of: () => signal(state), watch: () => () => {} } },
      ],
    });

    const row = TestBed.createComponent(ModelTableRow);

    row.componentRef.setInput('model', model({ id: 'comb', name: 'comb' }));
    row.componentRef.setInput('models', []);
    await row.whenStable();

    expect(row.nativeElement.textContent).toContain(
      'At least 25.00 g, plate 2 unknown, 1 piece not counted',
    );
  });
});
