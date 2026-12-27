import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { ModelStore } from '../data/model-store';
import { ModelParts } from './model-parts';

const PART = {
  quantity: 1,
  kind: 'needed',
  version: 1,
  good_pieces: 0,
  failed_prints: 0,
  has_unknown_prints: false,
};

describe('the parts of a model', () => {
  it('says what is on each plate, and never guesses contents that are not known', async () => {
    const detail = {
      parts: [{ id: 'frame', revisions: [{ id: 'r1' }] }],
    };

    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: ModelStore, useValue: { detail: { data: signal(detail) } } },
      ],
    });

    const fixture = TestBed.createComponent(ModelParts);

    fixture.componentRef.setInput('modelId', 'm1');
    fixture.componentRef.setInput('parts', {
      parts: [{ ...PART, id: 'frame', name: 'Frame' }],
      removed: [{ id: 'old', name: 'Clip', quantity: 1, kind: 'needed', version: 1 }],
    });
    TestBed.tick();

    const plate = { name: 'Plate 01', version: 1, unassigned_objects: [] };

    TestBed.inject(HttpTestingController)
      .expectOne('/api/v1/imports/models/m1/plates')
      .flush({
        plates: [
          {
            ...plate,
            plate_id: 'a',
            slicer_plate_id: '01',
            contents: [{ revision_id: 'r1', copies: 2 }],
            contents_known: true,
          },
          {
            ...plate,
            plate_id: 'b',
            slicer_plate_id: '02',
            name: 'Plate 02',
            contents: [],
            contents_known: false,
          },
        ],
      });
    await fixture.whenStable();

    const text = (fixture.nativeElement as HTMLElement).textContent!;

    expect(text).toContain('2 × Frame');
    expect(text).toContain('Not set');
    expect(text).toContain('Plate 01');
  });
});
