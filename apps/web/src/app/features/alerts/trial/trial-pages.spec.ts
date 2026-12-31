import { HttpRequest, provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideLocationMocks } from '@angular/common/testing';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter, withComponentInputBinding } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { forgetKeptSaves } from '../../../core/saves/save-testing';
import { BUILT_PAGES } from '../../../core/shell/built-pages';
import { ShortcutsSetting } from '../../../core/shell/shortcuts-setting';
import { FORM_SURFACES } from '../../../shared/ui/forms';
import { Surfaces } from '../../../shared/ui/surface';
import { alertsRoutes } from '../alerts.routes';
import { alertLinks } from '../data/alert-links';
import { detectionLinks } from '../detection/detection-links';
import type { DetectionPageView } from '../detection/detection-words';
import { TrialData } from './trial-data';
import { draft, example, examplePage, ownPage, picture } from './trial-spec-data';
import { Mistake, TRIAL, TrialPageData } from './trial-words';

const API = '/api/v1/ai/trial';
const DETECTION = '/api/v1/ai/detection/page';
const STATUS = '/api/v1/ai/status';
const UPLOAD = '/api/v1/ai/uploads/trials/own-draft/pictures';
const SAVED_PRINTS = '/api/v1/ai/saved-prints';

const CAMERA: DetectionPageView = {
  source: 'own',
  settings: { sensitivity: 'normal', persistence_s: 30, keep_recent_s: 1800, version: 1 },
  switches: [
    { source: 'own', is_on: false, changed_at: null, blocked_by: 'trial_needed', version: 0 },
  ],
  this_print: null,
  earlier_prints: [],
  model: {
    name: null,
    node_name: 'AI computer',
    state: 'not_configured',
    not_checking_since: null,
    changed_since_trial: false,
  },
  trial: null,
  recent_pictures: { count: 0, size_bytes: null },
  expected_sizes: {},
};

describe('the camera detection trial', () => {
  afterEach(() => forgetKeptSaves());

  async function open(path: string) {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideLocationMocks(),
        { provide: FORM_SURFACES, useExisting: Surfaces },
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
        const [request] = http
          .match(
            (sent) =>
              sent.method === method &&
              (path.includes('?') ? sent.urlWithParams : sent.url) === path,
          )
          .filter((one) => !one.cancelled);

        expect(request).toBeDefined();

        return request;
      });

      match.flush(value);
      harness.detectChanges();

      return match.request;
    }

    return { answer, button, content, http, root, router };
  }

  const inSurface = (words: string, selector = 'button') =>
    vi.waitFor(() => {
      const match = [...document.querySelectorAll<HTMLButtonElement>(selector)].find(
        (one) => one.textContent?.trim() === words,
      );

      expect(match).toBeDefined();

      return match!;
    });

  it('links Alerts, detection, the trial, labelling and mistakes in both directions', async () => {
    const { answer, content, http, root, router } = await open(alertLinks.inbox);
    const inbox = {
      items: [],
      total: 0,
      limit: 24,
      offset: 0,
      has_groups: true,
      kind_counts: [],
      to_look_at_count: 0,
      all_count: 0,
      new_count: 0,
      failures_while_muted: 0,
      period_total: 0,
      has_any: false,
      as_of: '2026-01-15T17:31:00Z',
    };
    const watched = {
      printer: { state: 'idle', since: null, paused_until: null },
      camera: { has_camera: true, is_fresh: true, last_picture_at: null },
      detection: { is_on: false, blocked_by: null, attempt_id: null },
      kinds: 9,
      muted: [],
    };

    const follow = async (label: string, url: string) => {
      const link = await vi.waitFor(() => {
        content();
        const match = [...root().querySelectorAll('a')].find(
          (one) => one.textContent?.trim() === label,
        );

        expect(match).toBeDefined();

        return match!;
      });

      expect(link.getAttribute('href')).toBe(url);
      link.click();

      await vi.waitFor(() => expect(router.url).toBe(url));
    };

    const detectionPage = async () => {
      await answer(DETECTION, CAMERA);
      await answer('/api/v1/alerts/picture-keeping', { version: 1, keep_pictures_s: 604800 });
      await answer(SAVED_PRINTS, { blocked_by: null, items: [] });
    };

    expect(BUILT_PAGES.cameraDetection).toBe(true);
    await answer('/api/v1/inbox', inbox);
    await answer('/api/v1/inbox/watched', watched);
    await follow('Detection settings', alertLinks.detection);
    await detectionPage();

    await follow('Open trial', TRIAL);
    await answer(API, ownPage);

    const saveAnchor = alertLinks.detection + '#' + detectionLinks.saveRow;
    await follow('Save pictures of my next print for a trial', saveAnchor);
    await detectionPage();

    const saveSwitch = await vi.waitFor(() => {
      content();
      const control = root().querySelector<HTMLButtonElement>(
        '#save-pictures [aria-labelledby="save-label"]',
      );

      expect(control).toBeDefined();
      expect(control).not.toBeNull();

      return control!;
    });
    saveSwitch.click();
    await vi.waitFor(() =>
      expect(document.body.textContent).toContain('Save pictures of your next print?'),
    );
    (await inSurface('Cancel', '[role="dialog"] button')).click();
    await vi.waitFor(() => expect(document.querySelector('app-save-pictures-dialog')).toBeNull());

    await follow('Open trial', TRIAL);
    await answer(API, ownPage);
    await follow('Label 2 pictures', TRIAL + '/label');
    await answer(API + '/own-draft/pictures?show=all&offset=0&limit=200', {
      items: [picture('first', 0), picture('second', 1)],
      offset: 0,
      limit: 200,
      total: 2,
    });
    await vi.waitFor(() => expect(content()).toContain('Picture 1 of 2'));
    await follow('Stop for now', TRIAL);

    // The finished result becomes available while the trial page is open.
    TestBed.inject(TrialData).page.reload();
    await answer(API, examplePage);
    await answer(DETECTION, CAMERA);
    await answer(STATUS, { sample: false });
    await follow('What it got wrong', TRIAL + '/wrong?sensitivity=normal');
    await answer(API + '/example/mistakes', {
      items: [
        {
          sort: 'missed',
          kind: 'lifted_corner',
          labels: ['lifted_corner'],
          pictures: [picture('corner', 0)],
          not_checked: 0,
          not_checked_reason: null,
          explanation: 'corner_rose_slowly',
          said: 'nothing_wrong',
          said_kind: null,
          said_in: null,
        },
      ],
      total: 1,
      limit: 24,
      offset: 0,
      missed: 1,
      false_alarms: 0,
      sensitivity: 'normal',
    });
    await vi.waitFor(() => expect(content()).toContain('The corner lifted slowly.'));
    expect(content()).not.toContain('corner_rose_slowly');
    await follow('Back to trial', TRIAL + '?sensitivity=normal');
    await answer(DETECTION, CAMERA);
    await answer(STATUS, { sample: false });
    await follow('Keep alerts off', alertLinks.detection);
    await detectionPage();
    await follow('Alerts', alertLinks.inbox);
    await answer('/api/v1/inbox', inbox);
    await answer('/api/v1/inbox/watched', watched);
    http.verify();
  });

  it.each([
    [
      'no_printer',
      'invalid_reply',
      'Detection needs a printer with a camera.',
      'The answer couldn’t be used.',
    ],
    ['no_camera', 'no_frame', 'This printer has no camera.', 'No camera picture.'],
  ])('shows the %s block and the %s stop reason', async (block, stop, blockText, stopText) => {
    const { answer, button, content, http } = await open(TRIAL);

    await answer(API, {
      ...ownPage,
      new: {
        ...draft,
        state: 'stopped',
        run_blocked_by: block,
        current_run: { ...example.result!.run, state: 'stopped', done: 2, stop_reason: stop },
      },
    });

    await vi.waitFor(() => {
      expect(content()).toContain(blockText);
      expect(content()).toContain(stopText);
      expect(button('Continue from 2')?.getAttribute('aria-disabled')).toBe('true');
    });
    http.verify();
  });

  it.each(['all', 'skipped'])(
    'waits for a new selection when the pictured ID is missing from %s',
    async (show) => {
      const { answer, button, content, http, root, router } = await open(
        TRIAL + `/label?picture=missing&show=${show}`,
      );

      await answer(API, ownPage);
      await answer(API + `/own-draft/pictures?show=${show}&offset=0&limit=200`, {
        items: [{ ...picture('remaining', 0), skipped: show === 'skipped' }],
        limit: 200,
        offset: 0,
        total: 1,
      });

      await vi.waitFor(() => expect(content()).toContain('The selected picture is unavailable'));
      expect(button('Delete picture')).toBeUndefined();
      expect(button('Run trial')?.getAttribute('aria-disabled')).toBe('true');

      const setting = TestBed.inject(ShortcutsSetting);
      setting.set(true);
      for (const key of ['2', 's', 'Backspace']) {
        root().dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }));
      }

      expect(router.url).toContain('picture=missing');
      http.expectNone(API + '/own-draft/labels');

      button('Choose another picture')!.click();

      await vi.waitFor(() => {
        expect(router.url).toContain('picture=remaining');
        expect(content()).toContain('remaining.jpg');
      });
      expect(button('Delete picture')).toBeDefined();
      http.verify();
    },
  );

  it.each([TRIAL, TRIAL + '/wrong'])('accounts for the current result on %s', async (path) => {
    const { answer, content, http } = await open(path);

    await answer(API, {
      ...examplePage,
      with_result: {
        ...example,
        counts: { ...example.counts, skipped: 2, left_out: 1, not_labelled: 3 },
        result: { ...example.result!, checked: 610 },
      },
    });

    if (path === TRIAL) {
      await answer(DETECTION, {
        source: 'own',
        switches: [{ source: 'own', is_on: false, version: 1 }],
        settings: { sensitivity: 'normal' },
      });
      await answer(STATUS, { sample: false });
    } else {
      await answer(API + '/example/mistakes?sensitivity=normal&offset=0&limit=24', {
        items: [],
        total: 0,
        limit: 24,
        offset: 0,
        missed: 0,
        false_alarms: 0,
        sensitivity: 'normal',
      });
    }

    await vi.waitFor(() => {
      const shown = content();

      expect(shown).toContain('Checked 610 of 638 pictures');
      expect(shown).toContain('Not checked 28');
      expect(shown).toContain('Skipped 2');
      expect(shown).toContain('Left out 1');
      expect(shown).toContain('Not labelled 3');
      expect(shown).not.toContain('Checked 610 of 640 pictures');
    });
    http.verify();
  });

  it('asks the owner to review a trial again when its picture count increased', async () => {
    const { answer, button, http } = await open(TRIAL);
    const own = {
      ...example,
      kind: 'own',
      is_example: false,
      result: { ...example.result!, run: { ...example.result!.run, sample: false } },
    };

    await answer(API, { ...examplePage, with_result: own });
    await answer(DETECTION, {
      source: 'own',
      switches: [{ source: 'own', is_on: false, version: 1 }],
      settings: { sensitivity: 'normal' },
    });
    await vi.waitFor(() => expect(button('Delete trial')).toBeDefined());
    button('Delete trial')!.click();

    await vi.waitFor(() =>
      expect(document.body.textContent).toContain('Delete the trial and 640 pictures?'),
    );
    (await inSurface('Delete trial', '[role="dialog"] button')).click();

    await answer(API, {
      ...examplePage,
      with_result: { ...own, counts: { ...own.counts, pictures: 641 } },
    });

    await vi.waitFor(() => expect(document.body.textContent).toContain('review the current trial'));
    http.expectNone({ method: 'DELETE', url: API + '/' + own.id });

    (await inSurface('Keep', '[role="dialog"] button')).click();
    await vi.waitFor(() => expect(document.querySelector('[role="dialog"]')).toBeNull());
    button('Delete trial')!.click();

    await vi.waitFor(() =>
      expect(document.body.textContent).toContain('Delete the trial and 641 pictures?'),
    );
    http.verify();
  });

  it('leaves a replacement run alone when the previous run was confirmed for cancellation', async () => {
    const { answer, button, http } = await open(TRIAL);
    const run = { ...example.result!.run, id: 'old-run', state: 'running' };
    const running = { ...draft, state: 'running', current_run: run };
    const page = { ...ownPage, new: running };

    await answer(API, page);
    await vi.waitFor(() => expect(button('Cancel trial')).toBeDefined());
    button('Cancel trial')!.click();
    (await inSurface('Cancel this run')).click();

    const replacement = { ...page, new: { ...running, current_run: { ...run, id: 'new-run' } } };
    await answer(API, replacement);
    await answer(API, replacement);

    await vi.waitFor(() => expect(document.body.textContent).toContain('The open run changed.'));
    http.expectNone({ method: 'POST', url: API + '/own-draft/run/cancel' });
  });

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

  it('shows how to enable AI when a sample trial is blocked', async () => {
    const { answer, button, content, http, root } = await open(TRIAL);

    await answer(API, {
      ...examplePage,
      with_result: null,
      new: {
        ...example,
        is_example: false,
        state: 'preparing',
        result: null,
        run_blocked_by: 'ai_off',
      },
    });

    await vi.waitFor(() => {
      expect(button('Run trial')?.getAttribute('aria-disabled')).toBe('true');
      expect(content()).toContain('Turn on “Use AI” in Settings.');
      expect(root().querySelector('a[href="/settings/general#ai"]')).not.toBeNull();
    });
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
    expect(batch).toMatch(/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/);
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

  it('keeps the upload UUID when the remaining files are resumed', async () => {
    const { answer, button, content, http, root } = await open(TRIAL);

    await answer(API, ownPage);
    await vi.waitFor(() => expect(content()).toContain('Choose files'));

    const input = root().querySelector('input[type="file"]')!;
    const choose = (files: File[]) => {
      Object.defineProperty(input, 'files', { value: files, configurable: true });
      input.dispatchEvent(new Event('change'));
    };
    const file = (name: string) => new File(['fixture'], name);

    choose([file('one.jpg'), file('two.jpg')]);
    const first = await vi.waitFor(() => http.expectOne({ method: 'POST', url: UPLOAD }));
    const uploadId = (first.request.body as FormData).get('upload_id');
    await vi.waitFor(() => expect(content()).toContain('Cancel adding'));
    button('Cancel adding')!.click();
    first.flush({ outcome: 'added', picture_id: 'accepted', reason: null });
    await answer(API, ownPage);
    http.expectNone(UPLOAD);

    await vi.waitFor(() => expect(button('Add the other 1')).toBeDefined());
    button('Add the other 1')!.click();
    const second = await answer(
      UPLOAD,
      { outcome: 'added', picture_id: 'second', reason: null },
      'POST',
    );
    expect((second.body as FormData).get('upload_id')).toBe(uploadId);
    await answer(API, ownPage);

    choose([file('three.jpg')]);
    const third = await answer(
      UPLOAD,
      { outcome: 'added', picture_id: 'third', reason: null },
      'POST',
    );
    expect((third.body as FormData).get('upload_id')).not.toBe(uploadId);
    await answer(API, ownPage);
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
