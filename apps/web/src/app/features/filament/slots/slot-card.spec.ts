import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { Provider, inputBinding } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { cleanUpPage, setUpSurfaces, settle } from '../../../shared/ui/surface/surface-testing';
import { setUpOrganise } from '../../library/select/organise-testing';
import type { SlotOut } from '../data/filament-types';
import { amount } from '../text/test-amounts';
import { spoolRef } from '../weigh/weigh-testing';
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

async function card(place: SlotOut): Promise<HTMLElement> {
  const fixture = TestBed.createComponent(SlotCard, {
    bindings: [
      inputBinding('place', () => place),
      inputBinding('now', () => NOW),
      inputBinding('printerId', () => 'printer-1'),
      inputBinding('activeIsFresh', () => true),
    ],
  });
  await settle();

  return fixture.nativeElement as HTMLElement;
}

const cardText = async (place: SlotOut) => (await card(place)).textContent.replace(/\s+/g, ' ');

const LOADED: SlotOut = {
  ...UNKNOWN,
  amount: amount(),
  content: 'spool',
  spool: spoolRef(),
};

const drawingWidth = (element: HTMLElement) =>
  element.querySelector('app-spool-glyph svg')?.getAttribute('width');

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

describe('the picture of a slot', () => {
  beforeEach(async () => {
    await setUpOrganise();
  });

  afterEach(() => cleanUpPage());

  it('offers one Change spool button when a sample slot has a colour note', async () => {
    const element = await card({
      ...LOADED,
      spool: { ...LOADED.spool!, is_demo: true },
      colour_note: 'White',
    });
    const buttons = [...element.querySelectorAll('button')].map((button) =>
      button.textContent.trim(),
    );

    expect(buttons.filter((label) => label === 'Change spool')).toHaveLength(1);
    expect(element.textContent).toContain('The printer says slot 4 holds White');
  });

  it('draws the spool large in a slot and small in the row of the holder', async () => {
    expect(drawingWidth(await card(LOADED))).toBe('96');
    expect(drawingWidth(await card({ ...LOADED, slot_kind: 'external', channel: null }))).toBe(
      '44',
    );
  });

  it('draws an empty and an unknown slot differently, and neither as a spool', async () => {
    const empty = await card({ ...UNKNOWN, content: 'empty' });
    const unknown = await card(UNKNOWN);
    const picture = (element: HTMLElement) => element.querySelector('app-slot-picture')!.innerHTML;

    expect(drawingWidth(empty)).toBeUndefined();
    expect(drawingWidth(unknown)).toBeUndefined();
    expect(picture(empty)).not.toBe(picture(unknown));
  });
});

describe('the row of the spool holder on a phone', () => {
  beforeEach(async () => {
    await setUpSurfaces({
      phone: true,
      providers: [provideHttpClient() as unknown as Provider, provideHttpClientTesting()],
    });
  });

  afterEach(() => cleanUpPage());

  const HOLDER: SlotOut = { ...UNKNOWN, slot_kind: 'external', channel: null };

  it('leaves out "since" when the holder was never set', async () => {
    expect(await cardText(HOLDER)).toContain('Unknown. Outside the feeder.');
  });

  it('leaves the Change spool action to the separate colour note on a phone', async () => {
    const element = await card({
      ...LOADED,
      slot_kind: 'external',
      channel: null,
      colour_note: 'White',
    });

    expect(element.querySelector('app-slot-colour-note')).toBeNull();
    expect(
      [...element.querySelectorAll('button')].map((button) => button.textContent.trim()),
    ).not.toContain('Change spool');
  });

  it('says since when inside the sentence', async () => {
    const empty: SlotOut = { ...HOLDER, content: 'empty' };

    expect(await cardText({ ...empty, since: '2026-01-15T17:00:00Z' })).toContain(
      'Empty since 18:00. Outside the feeder.',
    );
    expect(await cardText({ ...empty, since_unknown: true })).toContain(
      'Empty since unknown. Outside the feeder.',
    );
  });
});
