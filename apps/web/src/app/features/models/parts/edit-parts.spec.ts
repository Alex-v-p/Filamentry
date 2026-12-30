import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { FORM_SURFACES } from '../../../shared/ui/forms';
import { Surfaces } from '../../../shared/ui/surface';
import { cleanUpPage, settle, setUpSurfaces } from '../../../shared/ui/surface/surface-testing';
import { openEditParts } from './edit-parts';
import { editOf, rebase } from './part-changes';
import type { Part } from './part-words';

function part(id: string, name: string, quantity: number): Part {
  return { id, name, quantity, kind: 'needed', version: 1 } as Part;
}

async function press(label: string): Promise<void> {
  const button = [...document.querySelectorAll<HTMLElement>('button, [data-menu-stop]')].find(
    (one) => (one.getAttribute('aria-label') ?? one.textContent!.trim()) === label,
  );

  expect(button, label).toBeTruthy();
  button!.click();
  await settle();
}

function setUpWithHttp() {
  TestBed.configureTestingModule({
    providers: [provideHttpClient(), provideHttpClientTesting()],
  });

  return setUpSurfaces({ providers: [{ provide: FORM_SURFACES, useExisting: Surfaces }] });
}

describe('merging parts in "Edit parts"', () => {
  afterEach(cleanUpPage);

  it('adds the needed numbers, and takes them off again with "Keep it"', async () => {
    const page = await setUpWithHttp();

    void openEditParts(
      TestBed.inject(Surfaces),
      { modelId: 'm1', parts: [part('l', 'Rail L', 4), part('r', 'Rail R', 4)] },
      page.opener,
    );
    await settle();

    await press('More for Rail R');
    await press('Merge into Rail L');
    await press('Keep it');
    await press('More for Rail R');
    await press('Merge into Rail L');
    await press('Save parts');

    const request = TestBed.inject(HttpTestingController).expectOne(
      '/api/v1/catalogue/models/m1/parts',
    );

    expect(request.request.body.parts.map((one: Part) => [one.id, one.quantity])).toEqual([
      ['l', 8],
      ['r', 4],
    ]);
    expect(request.request.body.parts[1].merge_into_id).toBe('l');
  });

  it('says under the field when two parts have the same name', async () => {
    const page = await setUpWithHttp();

    void openEditParts(
      TestBed.inject(Surfaces),
      { modelId: 'm1', parts: [part('l', 'Rail', 4), part('r', ' rail', 4)] },
      page.opener,
    );
    await settle();

    expect(document.body.textContent).toContain('There is already a part called Rail.');
    await press('Save parts');

    expect(document.querySelector('app-submit-summary')?.textContent).toContain(
      'There is already a part called Rail.',
    );
    TestBed.inject(HttpTestingController).expectNone('/api/v1/catalogue/models/m1/parts');
  });
});

describe('"Edit parts" after a change on another device', () => {
  const PARTS = '/api/v1/catalogue/models/m1/parts';
  const MODEL = '/api/v1/library/models/m1';
  const REFUSED = {
    code: 'changed_elsewhere',
    detail: 'It was changed on another device.',
    status: 409,
    about_key: true,
  };

  let http: HttpTestingController;

  async function openWith(...parts: Part[]): Promise<void> {
    const page = await setUpWithHttp();

    http = TestBed.inject(HttpTestingController);
    void openEditParts(TestBed.inject(Surfaces), { modelId: 'm1', parts }, page.opener);
    await settle();
  }

  async function typeName(index: number, name: string): Promise<void> {
    const field = document.querySelectorAll<HTMLInputElement>('input[type="text"][maxlength]')[
      index
    ];

    field.value = name;
    field.dispatchEvent(new Event('input'));
    await settle();
  }

  async function refuseSave(): Promise<void> {
    http.expectOne(PARTS).flush(REFUSED, { status: 409, statusText: 'Conflict' });
    await settle();
  }

  afterEach(cleanUpPage);

  it('keeps what was typed, shows the other change, and saves both', async () => {
    await openWith(part('l', 'Rail', 4), part('f', 'Frame', 1));
    await typeName(0, 'Drive rail');
    await press('Save parts');
    await refuseSave();
    http.expectOne(MODEL).flush({
      parts: [
        { ...part('l', 'Slide', 6), version: 2 },
        { ...part('f', 'Frame', 1), version: 1 },
        part('c', 'Clip', 2),
      ],
    });
    await settle();

    const text = document.body.textContent;

    expect(text).toContain('The parts changed on another device');
    expect(text).toContain('“Slide” now, was “Rail”. You chose “Drive rail”');
    expect(text).toContain('6 needed now, was 4 needed.');
    expect(text).toContain('Clip was added.');

    await press('Save parts');

    const rows = http.expectOne(PARTS).request.body.parts;

    expect(rows.map((one: Part) => [one.id, one.version, one.name, one.quantity])).toEqual([
      ['l', 2, 'Drive rail', 6],
      ['f', 1, 'Frame', 1],
      ['c', 1, 'Clip', 2],
    ]);
  });

  it('keeps what was typed when the other change doesn’t load', async () => {
    await openWith(part('l', 'Rail', 4));
    await typeName(0, 'Drive rail');
    await press('Save parts');
    await refuseSave();
    http.expectOne(MODEL).flush(null, { status: 500, statusText: 'Error' });
    await settle();

    expect(document.body.textContent).toContain('those changes didn’t load');

    await press('Save parts');

    expect(http.expectOne(PARTS).request.body.parts[0]).toMatchObject({
      name: 'Drive rail',
      version: 1,
    });
  });

  it('lists every invalid row at Save and focuses the first blank name without writing', async () => {
    await openWith(part('l', 'Rail', 4), part('f', 'Frame', 1));
    await typeName(0, '');
    await typeName(1, '');
    await press('Save parts');

    const summary = document.querySelector('app-edit-parts app-submit-summary')!;
    const names = document.querySelectorAll<HTMLInputElement>('app-part-table input[maxlength]');
    expect(summary.textContent).toContain('Part 1 needs a name.');
    expect(summary.textContent).toContain('Part 2 needs a name.');
    expect(document.activeElement).toBe(names[0]);
    http.expectNone(PARTS);
  });

  it('distinguishes a confirmed save without a receipt from closing without saving', async () => {
    const page = await setUpWithHttp();
    const http = TestBed.inject(HttpTestingController);
    const closed = openEditParts(
      TestBed.inject(Surfaces),
      { modelId: 'm1', parts: [part('l', 'Rail', 4)] },
      page.opener,
    );
    await settle();
    await typeName(0, 'Drive rail');
    await press('Save parts');

    const sent = http.expectOne(PARTS);
    const key = sent.request.headers.get('Idempotency-Key');
    sent.error(new ProgressEvent('error'));
    const lookup = await vi.waitFor(() => http.expectOne(`/api/v1/system/saves/${key}/outcome`));
    lookup.flush({ state: 'done' });
    await settle();

    await expect(closed).resolves.toBeNull();
    http.expectNone(PARTS);
  });

  it('restores both edited rows and checks the original save after reload', async () => {
    const parts = [part('l', 'Rail', 4), part('f', 'Frame', 1)];
    await openWith(...parts);
    await typeName(0, 'Drive rail');
    await typeName(1, 'Outer frame');
    await press('Save parts');
    const first = http.expectOne(PARTS);
    const key = first.request.headers.get('Idempotency-Key');
    first.error(new ProgressEvent('error'));
    await settle();
    const savedInTab = { ...sessionStorage };
    expect(sessionStorage.getItem('filamentry.unsettled.edit-parts-m1')).toContain('#edit-parts');

    cleanUpPage();
    Object.entries(savedInTab).forEach(([name, value]) =>
      sessionStorage.setItem(name, String(value)),
    );
    await openWith(...parts);
    const lookup = await vi.waitFor(() => http.expectOne(`/api/v1/system/saves/${key}/outcome`));
    lookup.flush({ state: 'closed' });
    await settle();

    const names = document.querySelectorAll<HTMLInputElement>('app-part-table input[maxlength]');
    expect([...names].map((input) => input.value)).toEqual(['Drive rail', 'Outer frame']);
    http.expectNone(PARTS);
    await press('Save parts');
    const retry = http.expectOne(PARTS);
    expect(retry.request.body).toEqual(first.request.body);
    expect(retry.request.headers.get('Idempotency-Key')).not.toBe(key);
  });
});

describe('rebase', () => {
  it('adds up a merge again with the numbers of the other device', () => {
    const before = [part('l', 'Rail L', 4), part('r', 'Rail R', 4)];
    const edits = [editOf(before[0], { quantity: 8 }), editOf(before[1], { merge_into_id: 'l' })];
    const latest = [part('l', 'Rail L', 5), part('r', 'Rail R', 6)];
    const { edits: rebased, added } = rebase(before, edits, new Map([['r', 4]]), latest);

    expect(rebased.map((one) => one.quantity)).toEqual([11, 6]);
    expect(added.get('r')).toBe(6);
  });

  it('undoes a merge into a part that is gone, and says that a part is gone', () => {
    const before = [part('l', 'Rail L', 4), part('r', 'Rail R', 4)];
    const edits = [editOf(before[0], { quantity: 8 }), editOf(before[1], { merge_into_id: 'l' })];
    const { edits: rebased, changes } = rebase(before, edits, new Map([['r', 4]]), [before[1]]);

    expect(rebased).toEqual([editOf(before[1])]);
    expect(changes[0]).toContain('Rail L was removed');
  });
});
