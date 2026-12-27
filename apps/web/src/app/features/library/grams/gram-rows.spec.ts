import { TestBed } from '@angular/core/testing';

import { model } from '../data/library-testing';
import { LibraryStore } from '../data/library-store';
import { openFilteredPage, removeOverlays } from '../filters/filtered-page-testing';
import type { GramRow } from './gram-text';

function gramRow(id: string, changes: Partial<GramRow> = {}): GramRow {
  return {
    model: {
      id,
      name: id,
      is_demo: false,
      favourite: false,
      preview_state: 'no_file',
      preview_file_id: null,
      needed_parts: 1,
      good_prints: 0,
      has_file: true,
    },
    grams: '12.50',
    source: 'slicer',
    estimate_state: null,
    colour_name: 'Black',
    material: 'PETG',
    plate: null,
    planned: null,
    plates_total: 1,
    more_matching_plates: 0,
    on_spools: null,
    reserve_g: null,
    waste_missing: false,
    ...changes,
  };
}

const answerWith = (matches: string[]) => ({
  matches: matches.map((id) => gramRow(id)),
  no_estimate: [gramRow('clip', { grams: null, source: null })],
  material_unknown: [gramRow('knob', { material: null })],
});

describe('Filament needed', () => {
  afterEach(() => {
    localStorage.clear();
    removeOverlays();
  });

  async function open() {
    const page = await openFilteredPage('/?maxg=50');

    await page.list([model({ id: 'comb', name: 'comb' })]);
    await page.contents();
    await page.answer('/api/v1/catalogue/grams', answerWith(['comb', 'hook']));
    await vi.waitFor(() => expect(page.text()).toContain('hook'));

    const rows = () =>
      [...page.harness.routeNativeElement!.querySelectorAll('[data-model-link]')].map((link) =>
        link.textContent?.trim(),
      );

    return { ...page, rows };
  }

  it('keeps matches apart from the ones without estimate or material', async () => {
    const { harness, rows } = await open();
    const lists = [...harness.routeNativeElement!.querySelectorAll('ul')]
      .map((list) =>
        [...list.querySelectorAll('[data-model-link]')].map((link) => link.textContent?.trim()),
      )
      .filter((names) => names.length > 0);

    expect(rows()).toEqual(['comb', 'hook', 'clip', 'knob']);
    expect(lists).toEqual([['comb', 'hook'], ['clip'], ['knob']]);
  });

  it('is asked again after a change to a model that the list doesn’t have', async () => {
    const { answer, contents, rows } = await open();

    // As archiving from the row's menu does: "hook" isn't among the listed models.
    TestBed.inject(LibraryStore).remove('hook');
    TestBed.inject(LibraryStore).refreshContents();
    await contents();
    await answer('/api/v1/catalogue/grams', answerWith(['comb']));

    await vi.waitFor(() => expect(rows()).not.toContain('hook'));
  });

  it('goes back to the rows on screen when the next question fails', async () => {
    const { router, fail, rows, address, text } = await open();

    await router.navigateByUrl('/?maxg=50&colour=Red');
    await fail('/api/v1/catalogue/grams');

    await vi.waitFor(() => expect(address()).not.toContain('Red'));
    expect(text()).toContain('The list didn’t load.');
    expect(rows()).toContain('hook');
  });

  it('offers "Set material" only for a plate that has an estimate to name', async () => {
    const page = await openFilteredPage('/?maxg=50&material=PETG');
    const unsaid = (id: string, source: GramRow['source']) =>
      gramRow(id, { material: null, source, plate: { plate_id: id, name: id, number: '1' } });

    await page.list([model({ id: 'knob', name: 'knob' })]);
    await page.contents();
    await page.answer('/api/v1/catalogue/grams', {
      matches: [],
      no_estimate: [],
      material_unknown: [unsaid('knob', 'slicer'), unsaid('clip', 'last_print')],
    });

    await vi.waitFor(() => expect(page.text()).toContain('clip'));

    const buttons = [...page.harness.routeNativeElement!.querySelectorAll('button')].filter(
      (button) => button.textContent?.trim() === 'Set material',
    );

    expect(buttons).toHaveLength(1);
  });
});
