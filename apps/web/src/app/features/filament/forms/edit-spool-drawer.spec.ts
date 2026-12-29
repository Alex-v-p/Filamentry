import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { Surfaces } from '../../../shared/ui/surface';
import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { answer, press, setUpOrganise, type } from '../../library/select/organise-testing';
import { openEditSpoolDrawer } from './edit-spool-drawer';

const SPOOL = '/api/v1/spools/black-a';

const stored = {
  id: 'black-a',
  code: 'B-04',
  label: 'Black A',
  material: 'PETG',
  colour_name: 'black',
  colour_hex: '#111111',
  brand: null,
  family: null,
  finish: null,
  lot: null,
  price: null,
  bought_net_g: '1000',
  notes: null,
  version: 1,
};

describe('the edit drawer', () => {
  let http: HttpTestingController;

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise();
  });

  afterEach(() => cleanUpPage());

  it('refuses a third decimal when editing the full weight and keeps the entry', async () => {
    openEditSpoolDrawer(TestBed.inject(Surfaces), { spoolId: 'black-a', field: null });
    await answer(http, SPOOL, stored);
    const full = 'app-purchase-fields [appSubmitField="full"] input';
    await type(full, '1.234');
    await press('Save');
    expect(document.activeElement).toBe(document.querySelector(full));
    expect(document.querySelector<HTMLInputElement>(full)?.value).toBe('1.234');
    expect(document.querySelector('app-submit-summary')?.textContent).toContain(
      'Use at most two decimals.',
    );
    http.expectNone(SPOOL);
  });

  it('clears descriptions without changing a capacity, a note or any stored grams', async () => {
    openEditSpoolDrawer(TestBed.inject(Surfaces), { spoolId: 'black-a', field: null });
    await answer(http, SPOOL, { ...stored, notes: 'Top shelf' });
    await press('Clear material');
    await press('Clear colour');
    await type('app-text-field input', '');
    await press('Save');
    const { body } = http.expectOne(SPOOL).request;
    expect(body).toMatchObject({
      label: null,
      material: null,
      colour_name: null,
      colour_hex: null,
      bought_net_g: '1000',
      notes: 'Top shelf',
    });
    expect(body).not.toHaveProperty('reading');
  });

  it('shows an invalid price by Save and focuses the field', async () => {
    openEditSpoolDrawer(TestBed.inject(Surfaces), { spoolId: 'black-a', field: null });
    await answer(http, SPOOL, stored);
    const price = 'app-purchase-fields input[inputmode="decimal"]';
    await type(price, '12.3.4');
    await press('Save');
    expect(document.activeElement).toBe(document.querySelector(price));
    expect(document.querySelector('app-submit-summary')?.textContent).toContain(
      'Use a number, like 21.99.',
    );
    http.expectNone(SPOOL);
  });

  it('brings both values into view after a change on another device', async () => {
    const shown: Element[] = [];

    Element.prototype.scrollIntoView = function (this: Element) {
      shown.push(this);
    };
    openEditSpoolDrawer(TestBed.inject(Surfaces), { spoolId: 'black-a', field: null });
    await answer(http, SPOOL, stored);
    await type('app-text-field input', 'Black Z');
    await press('Save');
    await answer(
      http,
      SPOOL,
      { code: 'changed_elsewhere', detail: 'Changed.', status: 409, about_key: true },
      409,
    );
    await answer(http, SPOOL, { ...stored, label: 'Black Q', version: 2 });
    await settle();

    expect(shown.map((element) => element.tagName)).toContain('APP-CONFLICT-VALUES');
  });
});
