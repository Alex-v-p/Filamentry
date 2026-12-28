import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { AiState } from '../../../core/ai/ai-state';
import type { components } from '../../../core/api/generated/api';
import { BUILT_PAGES } from '../../../core/shell/built-pages';
import { forgetKeptSaves } from '../../../core/saves/save-testing';
import { button, press } from '../testing';
import { AiSection } from './ai-section';

const CONTROLS: components['schemas']['ControlsOut'] = {
  ask_enabled: true,
  auto_accept_tags: false,
  auto_generate: true,
  background_expiry_s: 3600,
  detection_enabled: true,
  detection_persistence_s: 30,
  detection_sensitivity: 'normal',
  enabled: true,
  queue_limit: 20,
  run_timeout_s: 60,
  summaries_enabled: true,
  tags_enabled: true,
  version: 3,
};

async function openSection(configured = true) {
  TestBed.configureTestingModule({
    providers: [
      provideHttpClient(),
      provideHttpClientTesting(),
      provideRouter([]),
      {
        provide: AiState,
        useValue: {
          settings: {
            data: signal({
              ai_on: configured,
              node: { state: configured ? 'ready' : 'not_configured' },
            }),
          },
          refresh: () => undefined,
        },
      },
    ],
  });

  const http = TestBed.inject(HttpTestingController);
  const fixture = TestBed.createComponent(AiSection);

  await fixture.whenStable();
  http.expectOne('/api/v1/ai/controls').flush(CONTROLS);
  await fixture.whenStable();

  const switches = () => [
    ...(fixture.nativeElement as HTMLElement).querySelectorAll<HTMLButtonElement>('[role=switch]'),
  ];
  const states = () => switches().map((found) => found.getAttribute('aria-checked'));

  const turnOff = async () => {
    await press(switches()[0]);
    http.expectOne('/api/v1/ai/status').flush({ queued: { tags: 2 } });
    await vi.waitFor(() => expect(button('Keep AI on')).toBeTruthy());
  };

  return { element: fixture.nativeElement as HTMLElement, http, switches, states, turnOff };
}

const built = { ...BUILT_PAGES };

afterEach(() => {
  Object.assign(BUILT_PAGES, built);
  forgetKeptSaves();
  document.querySelectorAll('.cdk-overlay-container').forEach((element) => element.remove());
});

describe('the AI switches in the settings', () => {
  it('promise only what this version does', async () => {
    Object.assign(BUILT_PAGES, {
      ai: false,
      aiSettings: false,
      suggestedTags: false,
    });
    const { element, switches } = await openSection();

    expect(switches()).toHaveLength(1);
    expect(element.textContent).toContain('Not part of this version: written answers');
  });

  it('leads to no AI settings page when the page is switched off', async () => {
    BUILT_PAGES.aiSettings = false;
    const { element } = await openSection();

    expect(element.querySelectorAll('a')).toHaveLength(0);
  });

  it('come back with their link once the pages are switched on', async () => {
    Object.assign(BUILT_PAGES, {
      ai: true,
      aiSettings: true,
      searchByMeaning: true,
      suggestedTags: true,
    });

    const { element, switches } = await openSection();

    expect(switches()).toHaveLength(2);
    expect(element.querySelector('a[href="/settings/ai"]')).not.toBeNull();
    expect(element.textContent).not.toContain('Not part of this version');
  });

  it('shows off and disables both switches when the node has not been set up', async () => {
    const { element, http, states, switches } = await openSection(false);

    expect(states()).toEqual(['false', 'false']);
    expect(switches().map((one) => one.getAttribute('aria-disabled'))).toEqual(['true', 'true']);
    expect(element.textContent).toContain('Not set up');

    await press(switches()[0]);
    http.expectNone((request) => request.method !== 'GET');
  });

  it('go back when the owner decides against it', async () => {
    const { http, states, turnOff } = await openSection();

    await turnOff();
    await press(button('Keep AI on'));
    await vi.waitFor(() => expect(states()).toEqual(['true', 'false']));
    http.expectNone('/api/v1/ai/controls');
  });

  it('turn AI off after the question, with the loaded version', async () => {
    const { http, turnOff, states } = await openSection();

    await turnOff();
    await press(button('Turn AI off'));

    const sent = await vi.waitFor(() => http.expectOne('/api/v1/ai/controls'));

    expect(sent.request.body).toMatchObject({ enabled: false, version: 3 });
    expect(states()[0]).toBe('false');
  });
});
