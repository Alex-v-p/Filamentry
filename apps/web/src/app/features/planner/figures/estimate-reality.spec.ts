import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { EstimateReality } from './estimate-reality';

const ADDRESS = '/api/v1/planner/estimate-reality';

type Comparison = components['schemas']['EstimateRealityView'];

const PRINT: components['schemas']['ComparedPrint'] = {
  attempt_id: 'clip-01',
  name: 'Corner clip',
  ended_at: '2026-01-18T23:30:00Z',
  estimate_g: '100',
  used_g: '114',
  sources: ['measured', 'manual'],
  short_g: '3',
};

function comparison(count: number, overrides: Partial<Comparison> = {}): Comparison {
  const compared = count >= 5;

  return {
    prints: Array.from({ length: count }, (_, index) => ({
      ...PRINT,
      attempt_id: index === 0 ? PRINT.attempt_id : `clip-${index + 1}`,
    })),
    extra_percent: '8',
    fixed_g: '3',
    has_accepted_plan: true,
    difference_percent: compared ? 10 : null,
    enough_count: compared ? 9 : null,
    offered_percent: compared ? 11 : null,
    offered_enough_count: compared ? 11 : null,
    exceeds_limit: false,
    ...overrides,
  };
}

async function openBlock() {
  TestBed.configureTestingModule({
    providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
  });

  const fixture = TestBed.createComponent(EstimateReality);
  const http = TestBed.inject(HttpTestingController);
  fixture.componentRef.setInput('settingsVersion', 1);
  fixture.componentRef.setInput('typedExtra', 8);
  await fixture.whenStable();

  return { fixture, http };
}

function button(fixture: ComponentFixture<EstimateReality>, label: string): HTMLButtonElement {
  const block: HTMLElement = fixture.nativeElement;
  const buttons = [...block.querySelectorAll('button')];
  return buttons.find((item) => item.textContent?.trim().replace(/\s+/g, ' ') === label)!;
}

describe('Slicer and real use', () => {
  afterEach(() => TestBed.inject(HttpTestingController).verify());

  it('uses the generated API client for the comparison', async () => {
    const get = vi.spyOn(ApiClient.prototype, 'get');

    try {
      const { http } = await openBlock();
      http.expectOne({ method: 'GET', url: ADDRESS }).flush(comparison(0));
      expect(get).toHaveBeenCalledWith(ADDRESS);
    } finally {
      get.mockRestore();
    }
  });

  it('leaves omitted coverage and advice unknown after enough prints qualify', async () => {
    const { fixture, http } = await openBlock();
    const response = comparison(5);
    delete response.enough_count;
    delete response.offered_percent;
    http.expectOne(ADDRESS).flush(response);
    await fixture.whenStable();

    const block: HTMLElement = fixture.nativeElement;
    expect(block.textContent).toContain('about 10 % more than the slicer said');
    expect(block.textContent).not.toMatch(/enough for|You don’t need to change anything/);
    expect(block.querySelector('button[aria-label*="as extra"]')).toBeNull();
  });

  for (const count of [0, 4]) {
    it(`shows ${count} qualifying prints without a percentage or offer`, async () => {
      const { fixture, http } = await openBlock();
      http.expectOne({ method: 'GET', url: ADDRESS }).flush(comparison(count));
      await fixture.whenStable();

      expect(fixture.nativeElement.textContent).toContain(`and you have ${count}`);
      expect(fixture.nativeElement.textContent).not.toContain('%');
    });
  }

  it('keeps a qualifying print in the list when its end day is unknown', async () => {
    const { fixture, http } = await openBlock();
    const block: HTMLElement = fixture.nativeElement;
    http.expectOne(ADDRESS).flush(comparison(1, { prints: [{ ...PRINT, ended_at: null }] }));
    await fixture.whenStable();

    button(fixture, 'Show the print').click();
    await fixture.whenStable();

    const row = block.querySelector('li')!;
    expect(row.textContent).toContain(PRINT.name);
    expect(row.textContent).toContain('Unknown');
    expect(row.textContent).toContain('114 g');
  });

  it('shows the comparison, opens print links, and fills the unsaved setting', async () => {
    const { fixture, http } = await openBlock();
    const chosen = vi.spyOn(fixture.componentInstance.extraChosen, 'emit');
    const block: HTMLElement = fixture.nativeElement;
    http.expectOne({ method: 'GET', url: ADDRESS }).flush(comparison(12));
    await fixture.whenStable();

    expect(block.textContent).toContain('about 10 % more than the slicer said');
    expect(block.textContent).toContain('enough for 9 of these 12 prints, with 11 % for 11');
    expect(block.textContent).toContain('Your accepted plan keeps what it reserved.');

    const disclosure = button(fixture, 'Show the 12 prints');
    expect(disclosure.getAttribute('aria-expanded')).toBe('false');
    disclosure.click();
    await fixture.whenStable();

    expect(disclosure.getAttribute('aria-expanded')).toBe('true');
    const row = block.querySelector('li')!;
    expect(row.querySelector('a')?.getAttribute('href')).toBe('/printer/prints/clip-01');
    expect(row.textContent).toContain('19 Jan 2026');
    expect(row.textContent).toContain('Measured and Entered by you');
    expect(row.textContent).toContain('3 g short');

    const use = button(fixture, 'Use 11 %');
    expect(use.getAttribute('aria-label')).toBe('Use 11 % as extra on top of the estimate');
    use.click();
    fixture.componentRef.setInput('typedExtra', 11);
    await fixture.whenStable();

    expect(chosen).toHaveBeenCalledWith(11);
    expect(block.textContent).toContain('11 % is filled in, not saved yet.');
    http.expectNone(() => true);

    fixture.componentRef.setInput('settingsVersion', 2);
    await fixture.whenStable();
    const saved = comparison(12, {
      extra_percent: '11',
      offered_percent: null,
      offered_enough_count: null,
      enough_count: 11,
    });
    http.expectOne({ method: 'GET', url: ADDRESS }).flush(saved);
    await fixture.whenStable();

    expect(block.textContent).toContain('enough for 11 of these 12 prints');
    expect(block.textContent).not.toContain('filled in');
    expect(button(fixture, 'Use 11 %')).toBeUndefined();
  });

  it('shows the outlier case without a recommendation', async () => {
    const { fixture, http } = await openBlock();
    const response = comparison(5, {
      enough_count: 4,
      offered_percent: null,
      offered_enough_count: null,
    });
    http.expectOne(ADDRESS).flush(response);
    await fixture.whenStable();

    expect(fixture.nativeElement.textContent).toContain('One print was short.');
    expect(button(fixture, 'Use 11 %')).toBeUndefined();
  });

  it('shows the sample size when the maximum extra is insufficient', async () => {
    const { fixture, http } = await openBlock();
    const response = comparison(5, {
      exceeds_limit: true,
      difference_percent: null,
      enough_count: 3,
      offered_percent: null,
      offered_enough_count: null,
    });
    http.expectOne(ADDRESS).flush(response);
    await fixture.whenStable();

    const text = fixture.nativeElement.textContent;
    expect(text).toContain('5 prints first.');
    expect(text).toContain('No extra up to 50 %');
    expect(text).toContain('Some prints used far more than the slicer said.');
    expect(text).not.toMatch(/Your prints used|\d+\s*%\s*(more|less)/);
    expect(button(fixture, 'Use 11 %')).toBeUndefined();
  });

  it('can retry a comparison that failed to load', async () => {
    const { fixture, http } = await openBlock();
    http.expectOne(ADDRESS).flush(null, { status: 500, statusText: 'Server error' });
    await fixture.whenStable();

    expect(fixture.nativeElement.textContent).toContain('The comparison didn’t load');
    button(fixture, 'Try again').click();
    http.expectOne({ method: 'GET', url: ADDRESS }).flush(comparison(0));
    await fixture.whenStable();

    expect(fixture.nativeElement.textContent).toContain('and you have 0');
  });
});
