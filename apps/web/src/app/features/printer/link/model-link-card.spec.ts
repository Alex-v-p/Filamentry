import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { cleanUpPage, setUpSurfaces, settle } from '../../../shared/ui/surface/surface-testing';
import { ModelLinkCard } from './model-link-card';
import { ModelLinking } from './model-linking';

const PRINT = {
  id: 'print-1',
  version: 2,
  label: 'Test clip',
  contents: [],
  match: null,
  planned_run_id: null,
};

const CANDIDATE = {
  plate_id: 'plate-1',
  model_id: 'model-1',
  plate_count: 1,
  model_name: 'Clip',
  name: 'matches',
  colours: 'matches',
  time: 'unknown',
  file: 'unknown',
};

const PLATES = '/api/v1/imports/models/model-1/plates';

const MATCH = '/api/v1/printer/attempts/print-1/match';

/** Plate 1 as the accepted plan still wants it. */
const PLANNED = { plates: [{ plate_id: 'plate-1', plan: { plate: { planned_run_id: 'run-6' } } }] };

async function show(print: object) {
  TestBed.configureTestingModule({
    providers: [provideHttpClient(), provideHttpClientTesting()],
  });
  await setUpSurfaces();

  const fixture = TestBed.createComponent(ModelLinkCard);
  const http = TestBed.inject(HttpTestingController);

  fixture.componentRef.setInput('print', print);
  await settle();

  return { element: fixture.nativeElement as HTMLElement, http };
}

function button(root: Element, name: string): HTMLButtonElement | undefined {
  return [...root.querySelectorAll('button')].find((one) => one.textContent.includes(name));
}

describe('the model of a print', () => {
  afterEach(() => cleanUpPage());

  it('sends no second link while nobody knows about the first', async () => {
    const { element, http } = await show(PRINT);
    const url = MATCH;

    http.expectOne(`${url.slice(0, -6)}/candidates`).flush({ items: [CANDIDATE] });
    await settle();
    button(element, 'Yes, link it')!.click();
    await settle();
    http.expectOne(PLATES).flush(PLANNED);
    await settle();
    http.expectOne(url).error(new ProgressEvent('error'));
    await settle();

    button(element, 'Yes, link it')!.click();
    await settle();

    http.expectNone(url);
  });

  async function accept() {
    const shown = await show(PRINT);

    shown.http
      .expectOne('/api/v1/printer/attempts/print-1/candidates')
      .flush({ items: [CANDIDATE] });
    await settle();
    button(shown.element, 'Yes, link it')!.click();
    await settle();

    return shown;
  }

  it('says which planned print it is when the plan has one of the plate', async () => {
    const { http } = await accept();

    http.expectOne(PLATES).flush(PLANNED);
    await settle();

    expect(http.expectOne(MATCH).request.body).toMatchObject({
      plate_id: 'plate-1',
      planned_run_id: 'run-6',
    });
  });

  it('links nothing while it is unknown whether the plate is in the plan', async () => {
    const { http } = await accept();

    http.expectOne(PLATES).flush('', { status: 500, statusText: 'Broken' });
    await settle();

    http.expectNone(MATCH);
  });

  it('keeps the planned print of a print when its plate is chosen again', async () => {
    const linked = { ...PRINT, match: { plate_id: 'plate-1' }, planned_run_id: 'run-5' };
    const { http } = await show(linked);

    void TestBed.inject(ModelLinking).link(
      { print: linked as never, name: 'Test clip', plateId: 'plate-1', modelId: 'model-1' },
      { ended: () => undefined, again: () => undefined },
    );
    await settle();

    http.expectNone(PLATES);
    expect(http.expectOne(MATCH).request.body.planned_run_id).toBeUndefined();
  });

  it('offers no "Unlink" for a print that was logged for a part', async () => {
    const { element } = await show({ ...PRINT, contents: [{ model_name: 'Clip' }] });

    expect(element.textContent).toContain('Clip');
    expect(button(element, 'Unlink')).toBeUndefined();
  });
});
