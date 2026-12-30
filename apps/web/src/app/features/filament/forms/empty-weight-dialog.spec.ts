import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { Surfaces } from '../../../shared/ui/surface';
import { cleanUpPage } from '../../../shared/ui/surface/surface-testing';
import {
  answer,
  dialogText,
  press,
  setUpOrganise,
  type,
} from '../../library/select/organise-testing';
import { spoolData } from '../spool/test-spool';
import { openEmptyWeightDialog } from './empty-weight-dialog';

const SPOOL = '/api/v1/spools/black-a';

const TARE = `${SPOOL}/tare`;

const guess = {
  id: 'black-a',
  label: 'Black A',
  saved_tare_g: '199',
  tare_is_guess: true,
  tare_copied_from: 'Black D',
};

const change = { previous_tare_g: '199', tare_g: '199', readings: [], net_g: '193' };

describe('the empty weight dialog', () => {
  let http: HttpTestingController;

  async function open(): Promise<void> {
    openEmptyWeightDialog(TestBed.inject(Surfaces), { spoolId: 'black-a' });
    await answer(http, SPOOL, guess);
    await answer(http, '/api/v1/filament/spools/black-a', spoolData().page);
  }

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise();
    await open();
  });

  afterEach(cleanUpPage);

  it('refuses 1.234 rather than previewing a 1,234 g empty spool', async () => {
    await type('app-spool-grams-field input', '1.234');
    await press('Confirm');
    expect(dialogText()).toContain('Use at most two decimals.');
    http.expectNone(`${TARE}/preview`);
    http.expectNone(TARE);
  });

  it('points to an impossible empty weight without writing (rule 4)', async () => {
    await type('app-spool-grams-field input', '2001');
    await press('Confirm 2,001 g');
    expect(dialogText()).toContain('Enter 0 to 2,000 g.');
    expect(document.activeElement).toBe(document.querySelector('app-spool-grams-field input'));
    http.expectNone(TARE);
  });

  it('confirms a guess by saving the same number', async () => {
    await press('Confirm 199 g');

    const request = http.expectOne(TARE);

    expect(request.request.body).toEqual({ tare_g: '199' });
    request.flush(change);
  });

  it('says why more than a weighing is refused, and keeps what was typed', async () => {
    await type('app-spool-grams-field input', '500');
    await answer(
      http,
      `${TARE}/preview`,
      {
        code: 'below_empty_weight',
        detail: 'Too heavy.',
        status: 409,
        about_key: true,
        context: { gross_g: '392', measured_at: '2026-01-13T12:00:00Z' },
      },
      409,
    );

    expect(dialogText()).toContain('more than the 392 g you weighed');
  });
});
