import { Component, output } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { ActivatedRoute, convertToParamMap, provideRouter } from '@angular/router';
import { of } from 'rxjs';
import { afterEach, describe, expect, it } from 'vitest';

import { forgetKeptSaves } from '../../../core/saves/save-testing';
import { ComparePage } from '../compare/compare-page';
import type { CompareRequest } from '../compare/compare-types';
import {
  DETAIL_URL,
  PAGE_URL,
  headOf,
  openStore,
  pageOf,
  revisionOf,
  settle,
} from '../testing/model-testing';
import { CompareView } from './compare-view';

const COMPARE_URL = '/api/v1/catalogue/compare';

const OTHER_PAGE_URL = '/api/v1/catalogue/models/m2/page';

/** Only what it asks for matters here; its own tests cover what it shows. */
@Component({
  selector: 'app-compare-page',
  inputs: ['comparison', 'leftChoices', 'rightChoices', 'shown', 'modelLink', 'actions'],
  template: '',
})
class FakeComparePage {
  readonly chosen = output<never>();

  readonly swapped = output<void>();

  readonly shownChange = output<never>();

  readonly requested = output<CompareRequest>();
}

const side = (modelId: string, label: string) => ({
  ...revisionOf(label),
  model_id: modelId,
  model_name: modelId,
  revision_id: label,
  view_stored_file_id: null,
});

const ANSWER = { first: side('m1', 'a'), second: side('m1', 'b'), is_same_model: true, rows: [] };

async function openCompare(b: string) {
  TestBed.overrideComponent(CompareView, {
    remove: { imports: [ComparePage] },
    add: { imports: [FakeComparePage] },
  });

  const route = { queryParamMap: of(convertToParamMap({ a: 'a', b })) };
  const opened = await openStore(pageOf(), undefined, [
    provideRouter([]),
    { provide: ActivatedRoute, useValue: route },
  ]);
  const fixture = TestBed.createComponent(CompareView);

  document.body.append(fixture.nativeElement);
  await settle();

  const ask = async (request: CompareRequest) => {
    const page = fixture.debugElement.children.find(
      (child) => child.componentInstance instanceof FakeComparePage,
    )!;

    (page.componentInstance as FakeComparePage).requested.emit(request);
    await settle();
  };

  return { ...opened, ask };
}

describe('the comparison', () => {
  afterEach(() => {
    forgetKeptSaves();
    document.body.replaceChildren();
  });

  it('is read again whenever the page was, such as after a save or an Undo', async () => {
    const { answer, http, store } = await openCompare('b');

    await answer(COMPARE_URL, ANSWER);
    http.expectNone(COMPARE_URL);

    await new Promise((resolve) => setTimeout(resolve, 2));
    store.reload();
    await settle();
    await answer(PAGE_URL, pageOf());
    await answer(DETAIL_URL, {});

    http.expectOne((one) => one.url === COMPARE_URL);
  });

  it('can set the unit of a revision of the other model', async () => {
    const { answer, ask, element, request } = await openCompare('m2:z');

    await answer(COMPARE_URL, { ...ANSWER, second: side('m2', 'z'), is_same_model: false });
    await answer(OTHER_PAGE_URL, {
      ...pageOf({}, [revisionOf('z')]),
      model: headOf({ id: 'm2' }),
    });
    await ask({ action: 'set_unit', revisionId: 'z', asksFirst: false });

    const inches = [...element().querySelectorAll('label')].find((label) =>
      label.textContent!.includes('Inches'),
    )!;

    inches.click();
    await settle();
    [...element().querySelectorAll('button')]
      .find((button) => button.textContent!.includes('Save unit'))!
      .click();
    await settle();

    expect(request('/api/v1/library/revisions/z/unit', 'PUT').request.body.choice).toBe('inch');
  });
});
