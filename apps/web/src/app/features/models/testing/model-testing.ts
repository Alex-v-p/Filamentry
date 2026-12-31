/* Set-up for the tests of the model page: synthetic answers of the server, and a page to open on. */
import { provideHttpClient } from '@angular/common/http';
import {
  HttpTestingController,
  TestRequest,
  provideHttpClientTesting,
} from '@angular/common/http/testing';
import { EnvironmentProviders, Provider } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { PendingSaves } from '../../../core/saves/pending-saves';
import type { SaveOutcome } from '../../../core/saves/save-outcomes';
import { fakeSaving } from '../../../core/saves/save-testing';
import { FakeSurfaces } from '../../../shared/ui/forms/fake-surfaces';
import { FORM_SURFACES } from '../../../shared/ui/forms';
import { Surfaces } from '../../../shared/ui/surface';
import { ModelStore } from '../data/model-store';
import type { ModelHead, ModelPageView, Revision, SizeView } from '../data/model-types';

export const PAGE_URL = '/api/v1/catalogue/models/m1/page';

export const DETAIL_URL = '/api/v1/library/models/m1';

export function sizeOf(change: Partial<SizeView> = {}): SizeView {
  const numbers = { x: '25', y: '27', z: '12' };

  return {
    value: numbers,
    origin: 'assumed_mm',
    set_at: null,
    per_plate: [],
    in_file: null,
    in_file_origin: null,
    measured: null,
    file_numbers: numbers,
    mm_per_unit: '1',
    file_has_unit: false,
    ...change,
  };
}

export function revisionOf(label: string, change: Partial<Revision> = {}): Revision {
  return {
    id: label,
    part_id: 'p',
    label,
    note: null,
    version: 1,
    added_at: '2026-01-12T12:00:00Z',
    is_in_use: label === 'b',
    status: 'not_checked',
    fit: null,
    size: sizeOf(),
    prints: 0,
    prints_good: 0,
    prints_failed: 0,
    prints_cancelled: 0,
    last_print_material: null,
    has_file: true,
    view_file_id: null,
    view_stored_file_id: null,
    in_use_after_deleting: null,
    delete_refusal: null,
    plates: null,
    ...change,
  } as Revision;
}

export function headOf(change: Partial<ModelHead> = {}): ModelHead {
  return {
    id: 'm1',
    name: 'Sleeve',
    version: 1,
    basis: 'basis-1',
    description: null,
    description_origin: null,
    notes: null,
    creator: null,
    licence: null,
    other_names: [],
    collections: [],
    tags: [],
    own_tags_only: false,
    links: [],
    related: [],
    same_file: [],
    is_favourite: false,
    is_archived: false,
    is_demo: false,
    is_simple: true,
    only_part_id: 'p',
    ...change,
  } as ModelHead;
}

export function pageOf(
  model: Partial<ModelHead> = {},
  revisions: Revision[] = [revisionOf('b'), revisionOf('a')],
  change: Partial<ModelPageView> = {},
): ModelPageView {
  return {
    model: headOf(model),
    shown: 'b',
    in_use: 'b',
    owner_chose: false,
    rev_missing: false,
    revisions,
    size: revisions[0]?.size ?? null,
    material: null,
    parts: null,
    next_revision_label: 'c',
    has_good_print: false,
    can: { print_again: null, archive: null, delete_revision: null },
    button: null,
    ...change,
  } as ModelPageView;
}

export function detailOf(prints: object[] = []): object {
  return {
    id: 'm1',
    files: [],
    parts: [
      {
        revisions: [
          { id: 'b', label: 'b', prints },
          { id: 'a', label: 'a', prints: [] },
        ],
      },
    ],
    prints_with_unknown_contents: [],
  };
}

/** Lets rendering and promises catch up. */
export async function settle(): Promise<void> {
  for (let round = 0; round < 4; round += 1) {
    TestBed.tick();
    await new Promise((resolve) => setTimeout(resolve));
  }
}

/** The data of a model page, with drawers and dialogs that show in the test page. */
export async function openStore(
  page: ModelPageView,
  detail = detailOf(),
  more: (Provider | EnvironmentProviders)[] = [],
) {
  const { lookUps, providers } = fakeSaving();

  TestBed.configureTestingModule({
    providers: [
      provideHttpClient(),
      provideHttpClientTesting(),
      ModelStore,
      { provide: Surfaces, useExisting: FakeSurfaces },
      { provide: FORM_SURFACES, useExisting: FakeSurfaces },
      ...providers,
      ...more,
    ],
  });

  const http = TestBed.inject(HttpTestingController);
  const store = TestBed.inject(ModelStore);
  const surfaces = TestBed.inject(FakeSurfaces);

  /** The one open request for this address. */
  const request = (url: string, method = 'GET'): TestRequest =>
    http.expectOne((one) => one.url === url && one.method === method);

  const answer = async (url: string, body: object, method = 'GET'): Promise<void> => {
    request(url, method).flush(body);
    await settle();
  };

  /** What the page reads every minute, and each time the tab comes back into view. */
  const readAgain = async (next: ModelPageView): Promise<void> => {
    store.reload();
    TestBed.tick();
    await answer(PAGE_URL, next);
    await answer(DETAIL_URL, detail);
  };

  /** The page is read again, and the model was deleted on another device. */
  const findDeleted = async (): Promise<void> => {
    store.reload();
    TestBed.tick();
    refuse(request(PAGE_URL), 'not_found', 404);
    refuse(request(DETAIL_URL), 'not_found', 404);
    await settle();
  };

  /** The look-up of a save without an answer gets this result. */
  const lookUp = async (outcome: SaveOutcome): Promise<void> => {
    lookUps.answer = outcome;
    await TestBed.inject(PendingSaves).lookUpNow();
    await settle();
  };

  store.modelId.set('m1');
  TestBed.tick();
  await answer(PAGE_URL, page);
  await answer(DETAIL_URL, detail);

  return {
    http,
    store,
    surfaces: surfaces as unknown as Surfaces,
    element: () => surfaces.current!.element,
    isOpen: () => surfaces.current !== null,
    close: () => surfaces.current!.ref.close(),
    request,
    answer,
    readAgain,
    findDeleted,
    lookUp,
  };
}

export function refuse(request: TestRequest, code: string, status = 409): void {
  const problem = { code, detail: `Why: ${code}.`, status, title: code, type: 'about:blank' };

  request.flush(
    { ...problem, about_key: false, context: {}, errors: [] },
    { status, statusText: 'Refused' },
  );
}

/** Nothing came back: nobody knows whether it was saved. */
export function loseAnswer(request: TestRequest): void {
  request.error(new ProgressEvent('error'), { status: 0 });
}

/** The input or text area with this label. */
export function field(element: HTMLElement, label: string): HTMLInputElement {
  const found = [...element.querySelectorAll('label')].find((one) =>
    one.textContent!.trim().startsWith(label),
  );

  return element.querySelector<HTMLInputElement>(`#${found!.htmlFor}`)!;
}

export async function type(element: HTMLElement, label: string, text: string): Promise<void> {
  const input = field(element, label);

  input.value = text;
  input.dispatchEvent(new Event('input', { bubbles: true }));
  await settle();
}

export function button(element: HTMLElement, text: string): HTMLButtonElement {
  return [...element.querySelectorAll('button')].find((one) => one.textContent!.trim() === text)!;
}

export async function press(element: HTMLElement, text: string): Promise<void> {
  button(element, text).click();
  await settle();
}

/** A radio or tick box by its text. */
export async function choose(element: HTMLElement, text: string): Promise<void> {
  const label = [...element.querySelectorAll('label')].find((one) =>
    one.textContent!.trim().startsWith(text),
  )!;

  label.click();
  await settle();
}
