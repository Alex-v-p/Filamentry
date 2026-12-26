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
