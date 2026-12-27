import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { FORM_SURFACES } from '../../../shared/ui/forms';
import { Surfaces } from '../../../shared/ui/surface';
import { cleanUpPage, settle, setUpSurfaces } from '../../../shared/ui/surface/surface-testing';
import { openEditParts } from './edit-parts';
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
  });
});
