import { TestBed } from '@angular/core/testing';

import { PreferenceStore } from './preference-store';
import { ThemeService } from './theme';

const realMatchMedia = window.matchMedia;

function fakeColorScheme(isDark: boolean) {
  const query = Object.assign(new EventTarget(), { matches: isDark });

  window.matchMedia = () => query as unknown as MediaQueryList;

  return (next: boolean) => {
    query.matches = next;
    query.dispatchEvent(new Event('change'));
  };
}

const isNumber = (value: unknown): value is number => typeof value === 'number';

describe('preferences', () => {
  beforeEach(() => localStorage.clear());

  // Spec files can share one window: a fake that stays behind breaks the CDK in the next file.
  afterEach(() => {
    window.matchMedia = realMatchMedia;
  });

  it('follows the device until a theme is chosen, and remembers the choice', () => {
    const setDeviceDark = fakeColorScheme(false);
    const theme = TestBed.inject(ThemeService);
    const shown = () => {
      TestBed.tick();
      return document.documentElement.getAttribute('data-theme');
    };

    expect(shown()).toBe('light');

    setDeviceDark(true);
    expect(shown()).toBe('dark');

    theme.choose('light');
    expect(shown()).toBe('light');

    TestBed.resetTestingModule();

    expect(TestBed.inject(ThemeService).choice()).toBe('light');
  });

  it('ignores stored values that are not valid', () => {
    localStorage.setItem('filamentry.size', '"large"');
    localStorage.setItem('filamentry.other', '{broken');

    const store = TestBed.inject(PreferenceStore);

    expect(store.preference('size', 2, isNumber).value()).toBe(2);
    expect(store.preference('other', 3, isNumber).value()).toBe(3);
  });

  it('picks up a change from another tab', () => {
    const size = TestBed.inject(PreferenceStore).preference('size', 2, isNumber);

    localStorage.setItem('filamentry.size', '5');
    window.dispatchEvent(new StorageEvent('storage', { key: 'filamentry.size' }));

    expect(size.value()).toBe(5);
  });
});
