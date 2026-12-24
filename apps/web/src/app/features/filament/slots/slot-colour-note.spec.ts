import { HttpTestingController } from '@angular/common/http/testing';
import { inputBinding } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';

import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { answer, press, setUpOrganise, toastText } from '../../library/select/organise-testing';
import type { SlotOut } from '../data/filament-types';
import { amount } from '../text/test-amounts';
import { spoolRef } from '../weigh/weigh-testing';
import { SlotColourNote } from './slot-colour-note';

const ANSWER = '/api/v1/filament/slots/colour-answer';

const PLACE: SlotOut = {
  amount: amount(),
  channel: 2,
  colour_note: 'Red',
  content: 'spool',
  in_use: false,
  is_before_running_print: false,
  since: null,
  since_unknown: false,
  slot_kind: 'feeder',
  spool: spoolRef({ id: 'white', label: 'White' }),
};

describe('the note about another colour in a slot', () => {
  let http: HttpTestingController;

  let fixture: ComponentFixture<SlotColourNote>;

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise();
    fixture = TestBed.createComponent(SlotColourNote, {
      bindings: [inputBinding('place', () => PLACE), inputBinding('printerId', () => 'printer-1')],
    });
    document.body.append(fixture.nativeElement as HTMLElement);
    await settle();
  });

  afterEach(() => {
    (fixture.nativeElement as HTMLElement).remove();
    cleanUpPage();
  });

  it('undoes the answer that the server named', async () => {
    await press('White is right');
    await answer(http, ANSWER, { event_id: 'event-7' });

    expect(toastText()).toContain('White stays in slot 2');

    await press('Undo');

    http.expectOne('/api/v1/filament/undo/event-7');
  });

  it('offers no Undo when the answer was there already', async () => {
    await press('White is right');
    await answer(http, ANSWER, { event_id: null });

    expect(toastText()).not.toContain('Undo');
  });
});
