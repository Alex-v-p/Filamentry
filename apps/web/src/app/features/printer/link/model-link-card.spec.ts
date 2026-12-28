import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { cleanUpPage, setUpSurfaces, settle } from '../../../shared/ui/surface/surface-testing';
import { ModelLinkCard } from './model-link-card';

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

const MATCH = '/api/v1/printer/attempts/print-1/match';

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

  it('names only the plate: the server says which planned print it is', async () => {
    const { http } = await accept();
    const { body } = http.expectOne(MATCH).request;

    expect(body.plate_id).toBe('plate-1');
    expect(body.planned_run_id).toBeUndefined();
  });

  it('offers no "Unlink" for a print that was logged for a part', async () => {
    const { element } = await show({ ...PRINT, contents: [{ model_name: 'Clip' }] });

    expect(element.textContent).toContain('Clip');
    expect(button(element, 'Unlink')).toBeUndefined();
  });
});
