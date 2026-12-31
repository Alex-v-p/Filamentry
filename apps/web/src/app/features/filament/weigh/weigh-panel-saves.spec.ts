import { TestBed } from '@angular/core/testing';

import { FakeLookUps, problemBody } from '../../../core/saves/save-testing';
import { FakeSurfaces } from '../../../shared/ui/forms/fake-surfaces';
import { Toasts } from '../../../shared/ui/toast';
import {
  NEXT_URL,
  WeighPanelPage,
  cleanUpWeighing,
  keyOf,
  setUpWeighing,
} from './weigh-panel-testing';
import { preview, result, spoolRef } from './weigh-testing';

const UNAVAILABLE = { status: 503, statusText: 'Unavailable' };

describe('saving in the weigh panel', () => {
  let page: WeighPanelPage;
  let lookUps: FakeLookUps;
  let messages: string[];

  beforeEach(async () => {
    ({ lookUps } = setUpWeighing());

    messages = [];
    vi.spyOn(TestBed.inject(Toasts), 'success').mockImplementation((text) => {
      messages.push(text);
    });

    page = await WeighPanelPage.open();
  });

  afterEach(cleanUpWeighing);

  it('takes one extra tap to use the measured grams, with a separate key (rule 5)', async () => {
    await page.weigh('356');
    await page.press('Save weight');
    const weight = page.save();
    const evidence = { attempt_id: 'clip', version: 3, basis: 'before' };
    weight.flush(result({ measures: { ...evidence, name: 'Clip', used_g: '23', reason: null } }));
    await page.settle();

    const url = '/api/v1/filament/weigh-ins/weigh-in-1/apply';
    page.http.expectNone(url);
    expect(page.finished).toBe(0);
    expect(document.activeElement?.textContent?.trim()).toBe('Use 23 g');
    await page.press('Use 23 g');
    const use = page.http.expectOne(url);
    expect(use.request.body).toEqual(evidence);
    expect(keyOf(use)).not.toBe(keyOf(weight));
    use.flush({ event_id: 'use-event', used_g: '23' });
    await page.settle();
    expect(page.finished).toBe(1);
    expect(messages).toContain('Clip · 23 g used');
  });

  it('Later leaves the reading alone', async () => {
    await page.weigh('356');
    await page.press('Save weight');
    page.save().flush(
      result({
        measures: { attempt_id: 'clip', version: 3, basis: 'before', used_g: '23', reason: null },
      }),
    );
    await page.settle();
    await page.press('Later');
    expect(page.finished).toBe(1);
    page.http.expectNone('/api/v1/filament/weigh-ins/weigh-in-1/apply');
  });

  it('refuses stale evidence without saving or undoing the weight again', async () => {
    await page.weigh('356');
    await page.press('Save weight');
    page.save().flush(
      result({
        measures: { attempt_id: 'clip', version: 3, basis: 'old', used_g: '23', reason: null },
      }),
    );
    await page.settle();
    await page.press('Use 23 g');
    page.http
      .expectOne('/api/v1/filament/weigh-ins/weigh-in-1/apply')
      .flush(problemBody('print_not_measured', 409, 'Check the print’s grams.'), {
        status: 409,
        statusText: 'Conflict',
      });
    await page.settle();
    expect(page.finished).toBe(0);
    expect(page.element.textContent).toContain('Weight saved');
    expect(page.saves()).toHaveLength(0);
    expect(messages).toEqual([]);
    await page.press('Later');
    expect(page.finished).toBe(1);
  });

  describe('and weighing the next one', () => {
    async function saveAndGoOn(): Promise<void> {
      await page.weigh('356');
      await page.press('Save and weigh next');
      page.save().flush(result());
      await page.settle();
    }

    const nextSpool = () => page.http.expectOne(({ url }) => url === NEXT_URL);

    it('saves once, however often Save is pressed while the next spool is looked up', async () => {
      await saveAndGoOn();

      const next = nextSpool();

      expect(next.request.params.getAll('not')).toEqual(['spool-b']);

      await page.press('Save');
      await page.pressEnter();
      page.enter('352');
      await page.pick('spool-x', 'White');
      await page.pressEnter();
      expect(page.saves()).toHaveLength(0);

      next.flush({ spool: spoolRef({ id: 'spool-c', label: 'Black C' }) });
      await page.settle();

      expect(messages).toEqual(['Saved. Next: Black C']);
      expect(page.weight.value).toBe('');
      expect(page.weight.readOnly).toBe(false);

      await page.type('300');
      await page.answerPreview(preview({ spool: spoolRef({ id: 'spool-c' }) }), 'spool-c');
      await page.press('Save weight');
      expect(page.save('spool-c').request.body).toMatchObject({ gross_g: '300' });
    });

    it('doesn’t read the saved spool again for its own save', async () => {
      await saveAndGoOn();
      nextSpool().flush({ spool: spoolRef({ id: 'spool-c', label: 'Black C' }) });
      await page.settle();

      // Only the read of when the panel opened.
      expect(page.http.match('/api/v1/filament/spools/spool-b')).toHaveLength(1);
    });

    it('is done when no spool is left', async () => {
      await saveAndGoOn();
      nextSpool().flush({ spool: null });
      page.http
        .expectOne(({ url, params }) => url === '/api/v1/filament' && params.has('needs'))
        .flush({ total: 0 });
      await page.settle();

      expect(messages).toEqual(['All spools weighed']);
      expect(page.finished).toBe(1);
    });

    it('asks for the empty weight that is open, and still goes on to the next spool', async () => {
      await page.weigh('640');
      await page.press('Save and weigh next');
      page.save().flush(result({ not_counted: 'empty_weight_unknown' }));
      await page.settle();
      nextSpool().flush({ spool: spoolRef({ id: 'spool-c', label: 'Black C' }) });
      await page.settle();

      expect(messages).toHaveLength(1);
      expect(messages[0]).toContain('640 g saved');
      expect(page.weight.value).toBe('');
    });

    it('names the typed grams when the next spool can’t be read', async () => {
      await page.weigh('640');
      await page.press('Save and weigh next');
      page.save().flush(result({ not_counted: 'empty_weight_unknown' }));
      await page.settle();
      nextSpool().flush(null, UNAVAILABLE);
      await page.settle();

      expect(messages).toHaveLength(1);
      expect(messages[0]).toContain('640 g saved');
      expect(page.finished).toBe(1);
    });

    it('still says that it was saved when the panel closes first', async () => {
      await saveAndGoOn();
      page.fixture.destroy();

      expect(messages).toEqual(['Black B: 155 g left']);
    });
  });

  describe('without an answer', () => {
    beforeEach(async () => {
      await page.weigh('356');
      await page.press('Save weight');
    });

    it('keeps the spool and the weight until the result is known', async () => {
      const first = page.save();

      await page.pick('spool-c', 'Black C');
      first.flush(null, UNAVAILABLE);
      await page.settle();
      await page.pick('spool-c', 'Black C');
      page.spoolPicker.addRequested.emit('Black E');
      await page.spoolPicker.open();

      expect(TestBed.inject(FakeSurfaces).current).toBeNull();
      expect(page.weight.readOnly).toBe(true);
      expect(page.element.textContent).not.toContain('isn’t saved');

      expect(page.element.textContent).not.toContain('Save weight');
      await page.press('Check again');

      const second = page.save();

      expect(keyOf(second)).toBe(keyOf(first));
      expect(second.request.body).toEqual(first.request.body);
    });

    it('sends another weight with a new key once the first is known not to be saved', async () => {
      const first = page.save();

      lookUps.answer = {
        state: 'refused',
        problem: problemBody('spool_retired', 409, 'It is used up.'),
      };
      first.flush(null, UNAVAILABLE);
      await vi.waitFor(async () => {
        await page.settle();
        expect(page.weight.readOnly).toBe(false);
      });

      expect(page.element.textContent).toContain('It is used up.');

      page.enter('352');
      await page.pressEnter();

      const second = page.save();

      expect(second.request.body).toMatchObject({ gross_g: '352' });
      expect(keyOf(second)).not.toBe(keyOf(first));
    });
  });

  describe('with an empty weight', () => {
    const emptyWeight = () => page.element.querySelector<HTMLInputElement>('#weigh-tare');

    beforeEach(async () => {
      await page.answerFacts(null);
      await page.weigh('240');
      page.enter('250', emptyWeight()!);
      await page.settle(600);
    });

    it('keeps both readings when reselecting the same spool', async () => {
      await page.pick('spool-b', 'Black B');
      expect(emptyWeight()!.value).toBe('250');
      expect(page.weight.value).toBe('240');
    });

    it('sends the one that was typed', async () => {
      await page.answerPreview(preview());
      await page.press('Save weight');

      expect(page.save().request.body).toMatchObject({ gross_g: '240', tare_g: '250' });
    });

    it('sends none after another one was saved in the dialog', async () => {
      await page.answerPreview(
        preview({ question: 'below_empty', after: null, below_empty_by_g: '10' }),
      );
      await page.press('Change the empty weight');
      TestBed.inject(FakeSurfaces).current!.ref.close({ tareG: '200' });
      await page.settle(600);
      await page.answerFacts('200');

      expect(emptyWeight()).toBeNull();
      await page.answerPreview(preview());
      await page.press('Save weight');

      expect(page.save().request.body).toMatchObject({ gross_g: '240', tare_g: null });
    });
  });
});
