import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { forgetKeptSaves } from '../../../core/saves/save-testing';
import { makeQuickFixtures } from '../../../core/api/quick-fixtures';
import { DRAFT_FORM, effect, PRINT } from '../../../shared/prints/result-form/result-form-testing';
import { FakeSurfaces } from '../../../shared/ui/forms/fake-surfaces';
import { PrintResultForms } from '../../../shared/prints/result-form/print-result-forms';
import type { ModelHead, ModelPageView } from '../data/model-types';
import { DetailsList } from '../details/details-list';
import { TagSection } from '../tags/tag-section';
import { SourceLinks } from '../sources/source-links';
import { DETAIL_URL, PAGE_URL, openStore, pageOf, refuse, settle } from '../testing/model-testing';
import { ModelActions } from './model-actions';
import { ModelHeader } from './model-header';

const ARCHIVE_URL = '/api/v1/catalogue/archive';

afterEach(() => {
  forgetKeptSaves();
  document.body.replaceChildren();
});

async function show(
  component: typeof TagSection | typeof ModelHeader | typeof SourceLinks | typeof DetailsList,
  page: ModelPageView,
) {
  const opened = await openStore(page, undefined, [provideRouter([]), ModelActions]);
  const fixture = TestBed.createComponent(component as typeof TagSection);
  const view: HTMLElement = fixture.nativeElement;

  document.body.append(view);
  await settle();

  return { ...opened, view };
}

describe('size on the model page', () => {
  it('names the size in its edit action', async () => {
    const { view } = await show(DetailsList, pageOf());

    expect(
      [...view.querySelectorAll('button')].map((button) => button.textContent?.trim()),
    ).toContain('Change size');
  });
});

describe('a change without a form', () => {
  it('takes a tag off at once and puts it back when the server says no', async () => {
    const tag = { tag: 'wall', state: 'manual', proposal_id: null, origin: null, applied_by: null };
    const page = pageOf({ tags: [tag] as ModelHead['tags'] });
    const { answer, request, view } = await show(TagSection, page);

    view.querySelector<HTMLElement>('[aria-label="Remove the tag wall"]')!.click();
    await settle();
    expect(view.textContent).not.toContain('wall');

    refuse(request('/api/v1/library/models/m1/tags/remove', 'POST'), 'server_busy', 422);
    await settle();
    await answer(PAGE_URL, page);
    await answer(DETAIL_URL, {});
    expect(view.textContent).toContain('wall');
  });

  it('shows the archive at once and goes back when the server says no', async () => {
    const page = pageOf();
    const { answer, request, store } = await show(ModelHeader, page);

    TestBed.inject(ModelActions).archive(page.model, true, document.body);
    await settle();
    expect(store.data()!.model.is_archived).toBe(true);

    refuse(request(ARCHIVE_URL, 'POST'), 'server_busy', 422);
    await settle();
    await answer(PAGE_URL, page);
    expect(store.data()!.model.is_archived).toBe(false);
  });
});

describe('Archive while the model is printing', () => {
  it('can be chosen, says why not, and sends nothing', async () => {
    const page = pageOf({}, undefined, {
      can: { print_again: null, archive: 'printing_now', delete_revision: null },
    });
    const { element, http, view } = await show(ModelHeader, page);

    [...view.querySelectorAll('button')]
      .find((button) => button.textContent!.includes('More'))!
      .click();
    await settle();

    const item = [...element().querySelectorAll<HTMLElement>('[role="menuitem"]')].find((one) =>
      one.textContent!.includes('Archive'),
    )!;

    expect(item.getAttribute('aria-disabled')).not.toBe('true');
    item.click();
    await settle();

    expect(element().textContent).toContain('It’s printing now');
    http.expectNone(ARCHIVE_URL);
  });
});

describe('the plan on the model page', () => {
  it('leads to the planner from the reason not to archive', async () => {
    const page = pageOf({}, undefined, {
      can: { print_again: null, archive: 'planned', delete_revision: null },
    });
    const { element, view } = await show(ModelHeader, page);
    const go = vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true);

    [...view.querySelectorAll('button')]
      .find((button) => button.textContent!.includes('More'))!
      .click();
    await settle();
    [...element().querySelectorAll<HTMLElement>('[role="menuitem"]')]
      .find((one) => one.textContent!.includes('Archive'))!
      .click();
    await settle();
    [...element().querySelectorAll('button')]
      .find((button) => button.textContent!.includes('Open plan'))!
      .click();
    await settle();

    expect(go).toHaveBeenCalledWith('/planner');
  });

  const severalParts = (hasGoodPrint: boolean) =>
    pageOf({}, undefined, {
      button: null,
      parts: { parts: [] } as unknown as ModelPageView['parts'],
      has_good_print: hasGoodPrint,
      can: { print_again: 'several_parts', archive: null, delete_revision: null },
    });

  async function showHeader(hasGoodPrint: boolean, builds: object[]) {
    const opened = await show(ModelHeader, severalParts(hasGoodPrint));

    opened.http
      .match((request) => request.url === '/api/v1/planner/projects')
      .forEach((request) =>
        request.flush({ items: request.request.params.get('show') === 'open' ? builds : [] }),
      );
    await settle();

    return opened;
  }

  async function detailedPrint(view: HTMLElement, element: () => HTMLElement) {
    [...view.querySelectorAll('button')]
      .find((button) => button.textContent?.includes('More'))!
      .click();
    await settle();
    return [...element().querySelectorAll<HTMLElement>('[role="menuitem"]')].find((button) =>
      /Print again|Plan a print|Open plan/.test(button.textContent!),
    )!;
  }

  const openBuild = { project_id: 'build', model_id: 'm1', status: 'not_planned' };

  it('queues a multipart model in two taps, without an earlier-piece decision', async () => {
    const { view, http } = await showHeader(false, []);
    const tap = async (label: string) => {
      [...view.querySelectorAll('button')].find((b) => b.textContent?.trim() === label)!.click();
      await settle();
    };
    await tap('Plan this project');
    http
      .expectOne((req) => req.url === '/api/v1/planner/add/models')
      .flush({
        items: [{ model_id: 'm1', plates: 12 }],
      });
    await settle();
    await tap('Add 12 plates');
    const add = http.expectOne('/api/v1/planner/queue');
    expect(add.request.body).toMatchObject({ model_id: 'm1', sets: 1, mode: 'reuse' });
    http.expectNone((req) => req.url.endsWith('/printed-before'));
  });

  it('opens the shared outside-plan form in one tap even with an open build', async () => {
    const { view, http } = await showHeader(false, [openBuild]);
    const opened = vi.spyOn(TestBed.inject(PrintResultForms), 'open').mockResolvedValue({
      kind: 'cancelled',
    });
    const log = [...view.querySelectorAll('button')].find(
      (button) => button.textContent?.trim() === 'Log a print',
    )!;
    log.click();
    await settle();
    expect(opened).toHaveBeenCalledWith(
      { use: 'log', outsidePlan: true, about: { modelId: 'm1' } },
      log,
    );
    http.expectNone('/api/v1/planner/queue');
  });

  it('scene 5 starts an independent copy then records a failure in three taps', async () => {
    const { view, http } = await showHeader(false, [openBuild]);
    const surfaces = TestBed.inject(FakeSurfaces);
    surfaces.isPhone.set(true);
    const taps: string[] = [];
    async function tap(root: HTMLElement, label: string) {
      const button = [...root.querySelectorAll('button')].find(
        (one) => one.textContent?.trim() === label,
      )!;
      taps.push(label);
      button.click();
      await settle();
    }
    const { unknown, print } = makeQuickFixtures();
    const log = '/api/v1/printer/attempts';
    await tap(view, 'Log a print');
    http.expectOne(DRAFT_FORM).flush(unknown);
    await settle();
    http.expectOne('/api/v1/library/models/m1').flush({ name: 'Clip', parts: [] });
    http.expectOne('/api/v1/imports/models/m1/plates').flush({
      plates: [
        { name: 'Clip 1', plate_id: 'one' },
        { name: 'Clip 2', plate_id: 'two' },
      ],
    });
    await settle();
    await tap(surfaces.current!.element, 'Started');
    http
      .match(DRAFT_FORM)
      .filter((r) => !r.cancelled)
      .forEach((r) => r.flush(unknown));
    await settle();
    http
      .match(log + '/preview')
      .filter((r) => !r.cancelled)
      .forEach((r) => r.flush(effect()));
    await settle();
    const start = http.expectOne(log);
    expect(start.request.body).toMatchObject({
      status: 'started',
      model_id: 'm1',
      outside_plan: true,
      planned_run_id: null,
    });
    const running = {
      ...print,
      id: 'print',
      model_id: 'm1',
      version: 3,
      state: 'running',
      owner_result: null,
      usage_lines: [],
      confirmed_at: null,
      usage_confirmed: false,
      settlement_complete: false,
      settlement_number: null,
      outside_plan: true,
    };
    start.flush(running);
    await settle();
    const facts = { ...unknown, attempt_id: 'print', version: 3 };
    http
      .match(PRINT + '/form')
      .filter((r) => !r.cancelled)
      .forEach((r) => r.flush(facts));
    await settle();
    await tap(view, 'Failed');
    http.expectOne(PRINT).flush(running);
    http.expectOne(PRINT + '/form').flush(facts);
    await settle();
    http.expectOne(PRINT + '/confirm/preview').flush(effect());
    await settle();
    const failure = http.expectOne(PRINT + '/confirm');
    expect(failure.request.body).toMatchObject({
      result: 'failed',
      version: 3,
      lines: [{ grams: null }],
    });
    expect(taps).toHaveLength(3);
    http.expectNone(
      (request) => request.url.endsWith('/record') || request.url === '/api/v1/planner/queue',
    );
  });

  it('keeps the detailed parts form in More', async () => {
    const { view, element } = await showHeader(false, []);
    const go = vi.spyOn(TestBed.inject(Router), 'navigate').mockResolvedValue(true);

    (await detailedPrint(view, element)).click();
    await settle();

    expect(go).toHaveBeenCalledWith(['/models', 'm1'], { queryParams: { plan: '1' } });
  });

  it('keeps Open plan in More while a build is open', async () => {
    const { view, element } = await showHeader(false, [openBuild]);
    const go = vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true);

    expect(view.textContent).not.toContain('Plan a print');
    (await detailedPrint(view, element)).click();
    await settle();

    expect(go).toHaveBeenCalledWith('/planner');
  });
});
