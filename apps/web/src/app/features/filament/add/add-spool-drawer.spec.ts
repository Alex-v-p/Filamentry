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
    await press('PETG');
    await press('Black');
    await answerStart();
    await type('app-how-much-fields app-grams-field input', '392');
    await press('Use 199 g, like Black D. Marked as rough.');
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
    await fillIn();
  });

  afterEach(cleanUpPage);

  it('sends a copied empty weight as a guess', async () => {
    const request = await addSpool();

    expect(request.request.body).toMatchObject({
      label: 'Black E',
      reading: { gross_g: '392.00', tare_g: '199' },
      tare_copied_from: 'Black D',
    });
  });

  it('keeps it a guess when the form is closed without an answer and opened again', async () => {
    (await addSpool()).error(new ProgressEvent('error'));
    await settle();
    drawer.close();
    await settle();

    await open();

    // The look-up of the first try says it never arrived, and the form sends it again.
    const lookUps = http.match((one) => one.url !== SPOOLS);

    for (const request of lookUps.filter((one) => !one.cancelled)) {
      request.flush(
        { code: 'request_not_found', detail: 'Never arrived.', status: 404, about_key: true },
        { status: 404, statusText: 'Not found' },
      );
    }

    const again = await addSpool();

    expect(again.request.body).toMatchObject({ tare_copied_from: 'Black D' });
  });

  it('takes another number as the owner’s own', async () => {
    await type('app-how-much-fields app-grams-field:nth-of-type(2) input', '201');

    const request = await addSpool();

    expect(request.request.body).toMatchObject({ tare_copied_from: null });
  });

  it('says that the name is taken and offers the free one', async () => {
    const request = await addSpool();

    request.flush(
      { code: 'label_in_use', detail: 'Taken.', status: 409, about_key: true },
      { status: 409, statusText: 'Refused' },
    );
    await settle();

    expect(document.body.textContent).toContain('You already have a Black E. Try Black E.');
  });
});
