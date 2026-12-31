import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { SurfaceRef, Surfaces } from '../../../shared/ui/surface';
import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { press, setUpOrganise, type } from '../../library/select/organise-testing';
import { AddSpoolData, openAddSpoolDrawer } from './add-spool-drawer';

const SPOOLS = '/api/v1/spools';

const similar = { tare_g: '199', label: 'Black D' };

describe('"Add a spool"', () => {
  let http: HttpTestingController;
  let drawer: SurfaceRef<unknown>;

  /** Every new choice asks what a new spool starts with. */
  async function answerStart(): Promise<void> {
    await settle();

    for (const request of http.match((one) => one.url === '/api/v1/filament/new-spool')) {
      if (!request.cancelled) {
        request.flush({ name: 'Black E', expected_code: 'B-05', empty_weight: similar });
      }
    }

    await settle();
  }

  async function open(data: AddSpoolData = { name: '' }): Promise<void> {
    drawer = openAddSpoolDrawer(TestBed.inject(Surfaces), data);
    await answerStart();
  }

  async function fillIn(): Promise<void> {
    await press('More');
    await press('PETG');
    await press('Black');
    await answerStart();
    await type('app-text-field input', 'Black D');
    await press('Weigh');
    await type('app-how-much-fields app-spool-grams-field input', '392');
    await press('Use ≈199 g, like Black D. Marked as rough.');
  }

  /** What the server gets when "Add spool" is pressed. */
  async function addSpool() {
    await press('Add spool');

    return http.expectOne((request) => request.url === SPOOLS && request.method === 'POST');
  }

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise();
    await open();
  });

  afterEach(cleanUpPage);

  it('scene 8 takes two taps, opening and saving, with no invented facts', async () => {
    expect(document.body.textContent).not.toContain('B-05');
    const request = await addSpool();
    expect(request.request.body).toMatchObject({
      label: null,
      material: null,
      colour_name: null,
      colour_hex: null,
      bought_net_g: null,
      reading: null,
    });
    request.flush({ id: 'new', code: 'U-09', label: 'U-09', event_id: 'add-event' });
    await settle();
    expect(document.body.textContent).toContain('U-09');
    expect(document.body.textContent).toContain('Undo');
  });

  it('adds Black PLA in three taps and keeps its amount unknown', async () => {
    await press('Black PLA');
    const request = await addSpool();
    expect(request.request.body).toMatchObject({
      material: 'PLA',
      colour_name: 'Black',
      reading: null,
      bought_net_g: null,
    });
  });

  it('shows a hidden invalid price and keeps the literal text (rule 4)', async () => {
    await press('More');
    const price = 'app-purchase-fields input[inputmode="decimal"]';
    await type(price, 'not a price');
    await press('More');
    await press('Add spool');
    const field = document.querySelector<HTMLInputElement>(price)!;
    expect(field.value).toBe('not a price');
    expect(document.activeElement).toBe(field);
    expect(document.querySelector('app-submit-summary')?.textContent).toContain(
      'Use a number, like 21.99.',
    );
    http.expectNone(SPOOLS);
  });

  it('Full needs an actual capacity and focuses that field', async () => {
    await press('Full');
    await press('Add spool');
    expect(http.match(SPOOLS)).toHaveLength(0);
    expect(document.activeElement?.closest('app-spool-grams-field')?.textContent).toContain(
      'Full spool holds',
    );
    expect(document.querySelector('app-submit-summary')?.textContent).toContain(
      'Enter what a full spool holds.',
    );
  });

  it.each([
    ['Full', 'full'],
    ['Weigh', 'gross'],
    ['About', 'rough'],
  ])('refuses a third decimal in %s without replacing the typed weight (D4)', async (mode, key) => {
    await press(mode);
    const selector = `app-how-much-fields [appSubmitField="${key}"] input`;
    await type(selector, '1.234');
    const input = document.querySelector<HTMLInputElement>(selector)!;
    input.blur();
    await press('Add spool');
    http.expectNone(SPOOLS);
    expect(input.value).toBe('1.234');
    expect(document.activeElement).toBe(input);
    expect(input.closest('.field')?.textContent).toContain('Use at most two decimals.');
    expect(document.querySelector('app-submit-summary')?.textContent).toContain(
      'Use at most two decimals.',
    );
    expect(document.querySelector('[data-filament-left]')?.textContent).not.toContain('1,234');
  });

  it.each([
    ['12,34', '≈12.34 g', '12.34'],
    ['1,234', '≈1,234 g', '1234.00'],
  ])('takes three taps and one entry for Full with %s', async (typed, shown, grams) => {
    await press('Full');
    await type('app-how-much-fields input', typed);
    expect(document.querySelector('[data-filament-left]')?.textContent).toContain(shown);
    const request = await addSpool();
    expect(request.request.body).toMatchObject({
      bought_net_g: grams,
      reading: { rough_net_g: grams },
    });
  });

  it('keeps an invalid typed empty weight visible and out of the stock preview', async () => {
    await press('Weigh');
    await type('app-how-much-fields [appSubmitField="gross"] input', '1500');
    const tare = 'app-how-much-fields [appSubmitField="tare"] input';
    await type(tare, '1.234');
    await press('Add spool');
    expect(document.activeElement).toBe(document.querySelector(tare));
    expect(document.querySelector('app-submit-summary')?.textContent).toContain(
      'Use at most two decimals.',
    );
    http.expectNone((one) => one.url.endsWith('/filament-left'));
    http.expectNone(SPOOLS);
  });

  it('sends a copied empty weight as a guess', async () => {
    await fillIn();
    const request = await addSpool();

    expect(request.request.body).toMatchObject({
      label: 'Black D',
      reading: { gross_g: '392.00', tare_g: '199' },
      tare_copied_from: 'Black D',
    });
  });

  it('keeps it a guess when the form is closed without an answer and opened again', async () => {
    await fillIn();
    const first = await addSpool();
    first.error(new ProgressEvent('error'));
    await settle();
    drawer.close();
    await settle();

    await open();

    // An inconclusive lookup leaves the original request available for a retry.
    const lookUps = http.match((one) => one.url !== SPOOLS);

    for (const request of lookUps.filter((one) => !one.cancelled)) {
      request.flush(
        { code: 'request_not_found', detail: 'Never arrived.', status: 404, about_key: true },
        { status: 404, statusText: 'Not found' },
      );
    }

    await press('Check again');
    const again = http.expectOne((request) => request.url === SPOOLS && request.method === 'POST');

    const key = first.request.headers.get('Idempotency-Key');
    expect(key).toBeTruthy();
    expect(again.request.headers.get('Idempotency-Key')).toBe(key);
    expect(again.request.body).toEqual(first.request.body);
    expect(again.request.body).toMatchObject({ tare_copied_from: 'Black D' });
  });

  it('takes another number as the owner’s own', async () => {
    await fillIn();
    await type('app-how-much-fields app-spool-grams-field:nth-of-type(2) input', '201');

    const request = await addSpool();

    expect(request.request.body).toMatchObject({ tare_copied_from: null });
  });

  it('says that the name is taken and offers the free one', async () => {
    await fillIn();
    const request = await addSpool();

    request.flush(
      { code: 'label_in_use', detail: 'Taken.', status: 409, about_key: true },
      { status: 409, statusText: 'Refused' },
    );
    await settle();

    expect(document.body.textContent).toContain('You already have a Black D. Try Black E.');
  });
});
