import { afterEach, describe, expect, it } from 'vitest';

import { forgetKeptSaves } from '../../../core/saves/save-testing';
import type { Revision, SizeView } from '../data/model-types';
import {
  PAGE_URL,
  choose,
  field,
  openStore,
  pageOf,
  press,
  refuse,
  revisionOf,
  settle,
  sizeOf,
  type,
} from '../testing/model-testing';
import { openUnitDialog } from './unit-dialog';

const SAVE_URL = '/api/v1/library/revisions/b/unit';

const INCHES = sizeOf({ origin: 'set_by_you', mm_per_unit: '25.4' });

const NO_SHAPE = sizeOf({ value: null, origin: null, file_numbers: null, mm_per_unit: null });

const revisions = (size: SizeView, version = 1): Revision[] => [
  revisionOf('b', { size, version }),
  revisionOf('a'),
];

async function openUnit(size: SizeView, revisionId: string | null = 'b') {
  const page = revisionId ? pageOf({}, revisions(size)) : pageOf({}, [], { size: null });
  const opened = await openStore(page);

  openUnitDialog(opened.surfaces, { store: opened.store, revisionId }, document.body);
  await settle();

  return opened;
}

const choicesIn = (element: HTMLElement) => element.querySelectorAll('input[type="radio"]').length;

describe('the unit of a file', () => {
  afterEach(() => {
    forgetKeptSaves();
    document.body.replaceChildren();
  });

  it('asks before it replaces a unit from another device', async () => {
    const { element, answer, http, request } = await openUnit(sizeOf());

    await choose(element(), 'Centimetres');
    await press(element(), 'Save unit');
    refuse(request(SAVE_URL, 'PUT'), 'changed_elsewhere');
    await settle();
    await answer(PAGE_URL, pageOf({}, revisions(INCHES, 2)));

    expect(element().textContent).toContain('Inches');
    http.expectNone({ url: SAVE_URL, method: 'PUT' });
  });

  it('keeps a choice when the page is read again', async () => {
    const { element, readAgain } = await openUnit(sizeOf());

    await choose(element(), 'Centimetres');
    await readAgain(pageOf({}, revisions(INCHES, 2)));

    expect(
      element().querySelector<HTMLInputElement>('input:checked')!.closest('label')!.textContent,
    ).toContain('Centimetres');
  });

  it('sets the other revisions without a unit as well', async () => {
    const { element, request } = await openUnit(sizeOf());

    await choose(element(), 'Inches');
    await press(element(), 'Save unit');

    expect(request(SAVE_URL, 'PUT').request.body).toMatchObject({
      choice: 'inch',
      also_revision_ids: ['a'],
    });
  });

  it.each([
    ['without a unit', sizeOf(), 'b', 5],
    ['with its own unit', sizeOf({ origin: 'file', file_has_unit: true }), 'b', 0],
    ['without a shape', NO_SHAPE, 'b', 0],
    ['that is not there yet', NO_SHAPE, null, 2],
  ] as const)('offers for a file %s only what can be saved', async (_, size, revisionId, count) => {
    const { element } = await openUnit(size, revisionId);

    expect(choicesIn(element())).toBe(count);
  });

  it('measures one side of a file without a shape, and can take that away again', async () => {
    const measured = { x: '92', y: null, z: null };
    const { element, request } = await openUnit({ ...NO_SHAPE, measured, origin: 'measured' });

    expect(field(element(), 'Width').value).toBe('92');

    await type(element(), 'Width', '');
    await press(element(), 'Save size');

    expect(request(SAVE_URL, 'PUT').request.body).toMatchObject({
      choice: null,
      measured_mm: { x: null, y: null, z: null },
    });
  });

  it('closes an unchanged size with one tap and no write', async () => {
    const measured = { x: '92', y: null, z: null };
    const { element, http, isOpen } = await openUnit({ ...NO_SHAPE, measured, origin: 'measured' });

    await press(element(), 'Save size');

    expect(isOpen()).toBe(false);
    http.expectNone(SAVE_URL);
  });

  it('explains a missing measurement and focuses the first side on Save', async () => {
    const { element, http } = await openUnit(sizeOf());

    await choose(element(), 'I measured it myself');
    await press(element(), 'Save unit');

    expect(element().querySelector('app-submit-summary')?.textContent).toContain(
      'Enter at least one side you measured.',
    );
    expect(document.activeElement).toBe(field(element(), 'Width'));
    http.expectNone(SAVE_URL);
  });

  it('saves a unit after a wrong size was typed', async () => {
    const { element, request } = await openUnit(sizeOf());

    await choose(element(), 'I measured it myself');
    await type(element(), 'Width', '25 cm');
    await choose(element(), 'Centimetres');
    await press(element(), 'Save unit');

    expect(request(SAVE_URL, 'PUT').request.body).toMatchObject({
      choice: 'cm',
      measured_mm: null,
    });
  });
});
