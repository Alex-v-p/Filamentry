import { inputBinding } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { setUpOrganise } from '../../library/select/organise-testing';
import type { SlotOut } from '../data/filament-types';
import { SlotCard } from './slot-card';

const NOW = '2026-01-15T18:30:00Z';

const UNKNOWN: SlotOut = {
  amount: null,
  channel: 4,
  colour_note: null,
  content: 'unknown',
  in_use: false,
  is_before_running_print: false,
  since: null,
  since_unknown: false,
  slot_kind: 'feeder',
  spool: null,
};

async function cardText(place: SlotOut): Promise<string> {
  const fixture = TestBed.createComponent(SlotCard, {
    bindings: [
      inputBinding('place', () => place),
      inputBinding('now', () => NOW),
      inputBinding('printerId', () => 'printer-1'),
      inputBinding('activeIsFresh', () => true),
    ],
  });
  await settle();

  return (fixture.nativeElement as HTMLElement).textContent.replace(/\s+/g, ' ');
}

describe('the card of an unknown slot', () => {
  beforeEach(async () => {
    await setUpOrganise();
  });

  afterEach(() => cleanUpPage());

  it('says that a slot was never set', async () => {
    expect(await cardText(UNKNOWN)).toContain('You haven’t set this one');
  });

  it('says since when for a slot that the owner set to unknown', async () => {
    const text = await cardText({ ...UNKNOWN, since: '2026-01-15T17:00:00Z' });

    expect(text).toContain('Slot 4 since 18:00');
    expect(text).toContain('Unknown');
    expect(text).not.toContain('haven’t set');
  });
});
