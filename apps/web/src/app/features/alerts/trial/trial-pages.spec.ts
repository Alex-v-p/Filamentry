import { HttpRequest, provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideLocationMocks } from '@angular/common/testing';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter, withComponentInputBinding } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { forgetKeptSaves } from '../../../core/saves/save-testing';
import { ShortcutsSetting } from '../../../core/shell/shortcuts-setting';
import { alertsRoutes } from '../alerts.routes';
import { TrialData } from './trial-data';
import { draft, example, examplePage, ownPage, picture } from './trial-spec-data';
import { Mistake, TRIAL, TrialPageData } from './trial-words';

const API = '/api/v1/ai/trial';
const DETECTION = '/api/v1/ai/detection/page';
const STATUS = '/api/v1/ai/status';
const UPLOAD = '/api/v1/ai/uploads/trials/own-draft/pictures';

describe('the camera detection trial', () => {
  afterEach(() => forgetKeptSaves());

  async function open(path: string) {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideLocationMocks(),
        provideRouter([{ path: 'alerts', children: alertsRoutes }], withComponentInputBinding()),
      ],
    });

    const harness = await RouterTestingHarness.create(path);
    const http = TestBed.inject(HttpTestingController);
    const router = TestBed.inject(Router);

    router.setUpLocationChangeListener();
    const root = () => harness.routeNativeElement!;
    const content = () => {
      harness.detectChanges();

      return root().textContent ?? '';
    };
    const button = (words: string) =>
      [...root().querySelectorAll('button')].find((one) => one.textContent?.trim() === words);

    async function answer(
      path: string,
      value: object,
      method = 'GET',
    ): Promise<HttpRequest<unknown>> {
      const match = await vi.waitFor(() => {
        const [request] = http.match({ url: path, method }).filter((one) => !one.cancelled);

        expect(request).toBeDefined();

        return request;
      });

      match.flush(value);
      harness.detectChanges();

      return match.request;
    }

    return { answer, button, content, http, root, router };
  }

  it('shows the example figures and selects High with no new trial or printer request', async () => {
    const { answer, button, content, http, router } = await open(TRIAL);

    await answer(API, examplePage);
    await answer(DETECTION, {
      source: 'own',
      switches: [{ source: 'own', is_on: false, version: 1 }],
      settings: { sensitivity: 'normal' },
    });
    await answer(STATUS, { sample: false, vision_model: 'Synthetic picture model' });

    await vi.waitFor(() => {
      expect(content()).toContain('Example trial');
      expect(button('Turn on with Medium')?.getAttribute('aria-disabled')).toBe('true');
    });

    expect(content()).toContain('Sample');
    expect(content()).not.toContain('Synthetic picture model');
    expect(content()).toContain('6 of 12');
    expect(content()).toContain('9 of 12');
    expect(content()).toContain('11 of 12');
    expect(content()).toContain('2 in 4 h 30 min, about 0.4 an hour');
    expect(content()).toContain('9 in 4 h 30 min, about 2 an hour');
    expect(content()).toContain('Checked 612 of 640 pictures');
    expect(content()).toContain('Not checked 28');
    expect(content()).toContain('the model answered too late');

    button('High')!.click();

    await vi.waitFor(() => {
      expect(router.url).toContain('sensitivity=high');
      expect(content()).toContain('Turn on with High');
    });

    http.verify();
  });

  it('uses the new sample run figures when the owner’s model returns none of the failures', async () => {
    const { answer, button, content, http } = await open(TRIAL);
    const real: TrialPageData = {
      ...examplePage,
      with_result: {
        ...example,
        is_example: false,
        result: {
          ...example.result!,
          checked: 640,
          not_checked: 0,
          not_checked_reasons: [],
          run: { ...example.result!.run, sample: false, model_version: 'Synthetic picture model' },
          figures: example.result!.figures.map((figure) => ({
            ...figure,
            failures_found: 0,
            turn_on_blocked_by: null,
          })),
        },
      },
    };

    await answer(API, real);
    await answer(DETECTION, {
      source: 'own',
      switches: [{ source: 'own', is_on: false, version: 1 }],
      settings: { sensitivity: 'normal' },
    });

    await vi.waitFor(() => expect(content()).toContain('None of 12'));
    expect(content()).toContain('Not on your printer');
    expect(content()).toContain('Synthetic picture model');
    expect(content()).not.toContain('Example trial');
    expect(button('Turn on with Medium')?.hasAttribute('aria-disabled')).toBe(false);
    http.verify();
  });

  it('shows progress for a sample trial and replaces it with the stored result', async () => {
    const { answer, button, content, http } = await open(TRIAL);
    const prepared = {
      ...example,
      id: 'samples',
      is_example: false,
      state: 'preparing',
      result: null,
    };
    const page = { ...examplePage, new: prepared, with_result: null };
    const run = {
      ...example.result!.run,
      id: 'synthetic-run',
      sample: false,
      model_version: 'Synthetic picture model',
      done: 262,
      state: 'running',
    };

    await answer(API, page);
    await vi.waitFor(() => expect(content()).toContain('Run trial'));
    button('Run trial')!.click();

    const sent = await answer(API + '/samples/run', run, 'POST');

    expect(sent.headers.has('Idempotency-Key')).toBe(true);
    await answer(API, { ...page, new: { ...prepared, state: 'running', current_run: run } });
    await vi.waitFor(() => expect(content()).toContain('Processed 262 of 640 pictures'));
    expect(content()).toContain('Checking 640 sample pictures');

    TestBed.inject(TrialData).page.reload();

    await answer(API, {
      ...page,
      new: null,
      with_result: {
        ...prepared,
        state: 'result',
        result: {
          ...example.result!,
          run: { ...run, done: 640, state: 'finished' },
        },
      },
    });
    await answer(DETECTION, {
      source: 'own',
      switches: [{ source: 'own', is_on: false, version: 1 }],
      settings: { sensitivity: 'normal' },
    });

    await vi.waitFor(() => expect(content()).toContain('Detection trial result'));
    expect(content()).toContain('Synthetic picture model');
    expect(content()).not.toContain('Example trial');
    http.verify();
  });

  it('labels while AI is off and lets the single-key switch govern the shortcuts', async () => {
    const { answer, button, content, http, root } = await open(TRIAL + '/label');

    await answer(API, ownPage);
    await answer(API + '/own-draft/pictures?show=all&offset=0&limit=200', {
      items: [picture('first', 0), picture('second', 1)],
      limit: 200,
      offset: 0,
      total: 2,
    });

    await vi.waitFor(() => expect(content()).toContain('Picture 1 of 2'));
    expect(content()).toContain('Needs AI');
    expect(button('Run trial')?.getAttribute('aria-disabled')).toBe('true');

    const setting = TestBed.inject(ShortcutsSetting);
    const key = () =>
      root().dispatchEvent(new KeyboardEvent('keydown', { key: '2', bubbles: true }));

    setting.set(false);
    key();
    http.expectNone(API + '/own-draft/labels');

    setting.set(true);
    key();

    const sent = await answer(
      API + '/own-draft/labels',
      { changed: 1, picture_ids: ['first'] },
      'PUT',
    );

    expect(sent.headers.has('Idempotency-Key')).toBe(true);
    expect(sent.body).toEqual({ picture_ids: ['first'], label: 'loose_strands', skipped: false });

    await answer(API, { ...ownPage, new: { ...draft, counts: { ...draft.counts, labelled: 1 } } });
    await vi.waitFor(() => expect(content()).toContain('Picture 2 of 2'));
    http.verify();
  });

  it('uploads one file at a time and names the skipped demo file', async () => {
    const { answer, content, http, root } = await open(TRIAL);

    await answer(API, ownPage);
    await vi.waitFor(() => expect(content()).toContain('Choose files'));

    const input = root().querySelector('input[type="file"]')!;
    const files = [new File(['fixture'], 'one.jpg'), new File(['fixture'], 'demo.jpg')];

    Object.defineProperty(input, 'files', { value: files });
    input.dispatchEvent(new Event('change'));

    const first = await vi.waitFor(() => http.expectOne({ method: 'POST', url: UPLOAD }));

    expect((first.request.body as FormData).get('file')).toBe(files[0]);
    const batch = (first.request.body as FormData).get('upload_id');
    const key = first.request.headers.get('Idempotency-Key');
    expect(key).toBeTruthy();
    http.expectNone(UPLOAD);
    first.flush({ outcome: 'added', picture_id: 'accepted', reason: null });

    const second = await answer(
      UPLOAD,
      { outcome: 'skipped', picture_id: null, reason: 'demo_picture' },
      'POST',
    );

    expect((second.body as FormData).get('upload_id')).toBe(batch);
    expect(second.headers.get('Idempotency-Key')).not.toBe(key);

    await answer(API, ownPage);
    await vi.waitFor(() =>
      expect(content()).toContain('1 is a demo picture, not from your printer (demo.jpg)'),
    );
    http.verify();
  });

  it('only deletes the pictures named by one false alarm', async () => {
    const { answer, content, root, http } = await open(TRIAL + '/wrong?show=false');
    const own: TrialPageData = {
      ...examplePage,
      with_result: {
        ...example,
        id: 'own-result',
        kind: 'own',
        is_example: false,
        result: {
          ...example.result!,
          run: { ...example.result!.run, sample: false, model_version: 'Synthetic picture model' },
        },
      },
    };
    const mistake: Mistake = {
      sort: 'false_alarm',
      kind: 'loose_strands',
      labels: ['nothing_wrong'],
      pictures: [picture('inside-1', 17), picture('inside-2', 18)],
      not_checked: 0,
      not_checked_reason: null,
      explanation: null,
      said: null,
      said_kind: null,
      said_in: null,
    };
    const mistakes = {
      items: [mistake],
      limit: 24,
      offset: 0,
      total: 1,
      missed: 0,
      false_alarms: 1,
      sensitivity: 'normal',
    };

    await answer(API, own);
    const wrongUrl =
      API + '/own-result/mistakes?sensitivity=normal&show=false_alarm&offset=0&limit=24';
    await answer(wrongUrl, mistakes);
    await vi.waitFor(() => expect(content()).toContain('2 pictures'));

    root()
      .querySelector<HTMLButtonElement>('button[aria-label="More for these pictures"]')!
      .click();

    const inSurface = (words: string) =>
      vi.waitFor(() => {
        const match = [...document.querySelectorAll<HTMLButtonElement>('button')].find(
          (one) => one.textContent?.trim() === words,
        );

        expect(match).toBeDefined();

        return match!;
      });

    (await inSurface('Delete these 2 pictures')).click();
    await vi.waitFor(() => expect(document.body.textContent).toContain('Delete these 2 pictures?'));
    (await inSurface('Delete 2 pictures')).click();

    const sent = await answer(
      API + '/own-result/pictures/delete',
      { changed: 2, picture_ids: ['inside-1', 'inside-2'] },
      'POST',
    );

    expect(sent.headers.has('Idempotency-Key')).toBe(true);
    expect(sent.body).toEqual({ picture_ids: ['inside-1', 'inside-2'] });
    await answer(API, own);
    await answer(wrongUrl, { ...mistakes, items: [], total: 0, false_alarms: 0 });
    http.verify();
  });
});
