import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { forgetKeptSaves } from '../../../core/saves/save-testing';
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

  const printButton = (view: HTMLElement) =>
    [...view.querySelectorAll('button')].find((button) =>
      /Print again|Plan a print|Open plan/.test(button.textContent!),
    );

  const openBuild = { project_id: 'build', model_id: 'm1', status: 'not_planned' };

  it('asks which parts before it plans a model with several parts', async () => {
    const { view } = await showHeader(false, []);
    const go = vi.spyOn(TestBed.inject(Router), 'navigate').mockResolvedValue(true);

    printButton(view)!.click();

    expect(go).toHaveBeenCalledWith(['/models', 'm1'], { queryParams: { plan: '1' } });
  });

  it('does not offer to plan a print while a build is open', async () => {
    const { view } = await showHeader(false, [openBuild]);
    const go = vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true);

    expect(view.textContent).not.toContain('Plan a print');
    printButton(view)!.click();

    expect(go).toHaveBeenCalledWith('/planner');
  });
});
