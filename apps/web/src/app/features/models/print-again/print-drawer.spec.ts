import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { Surfaces } from '../../../shared/ui/surface';
import { openPrintAgain } from './open-print-again';
import { answerOf } from './print-testing';

const URL = '/api/v1/catalogue/models/m1/print-again';

describe('the drawer of Print again', () => {
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => TestBed.inject(Surfaces));

  async function settle(): Promise<void> {
    TestBed.tick();
    await new Promise((resolve) => setTimeout(resolve));
    TestBed.tick();
  }

  function button(name: string): HTMLButtonElement {
    const all = [...document.querySelectorAll('button')];

    return all.find((one) => one.textContent!.trim() === name)!;
  }

  it('shows the answer and adds it once to the planning list', async () => {
    openPrintAgain(TestBed.inject(Surfaces), { modelId: 'm1', query: {} });
    await settle();
    http.expectOne(URL).flush(answerOf());
    await settle();
    // The lines of the answer are named once, so that the server offers spools for them.
    await new Promise((resolve) => setTimeout(resolve, 450));
    http.match(URL).forEach((one) => one.flush(answerOf()));
    await settle();

    expect(document.body.textContent).toContain('Enough');

    button('Add to plan').click();
    button('Add to plan').click();
    await settle();

    const request = http.expectOne(`${URL}/plan-item`);

    expect(request.request.body.basis).toBe('basis-1');
    expect(request.request.headers.get('Idempotency-Key')).toBeTruthy();

    request.flush({ project_id: 'x', run_ids: ['r'] });
    await settle();

    expect(document.body.textContent).toContain('Added to your planning list');
    expect(document.body.textContent).not.toMatch(/send to the printer|start printing/i);
  });
});
