import { TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';

import type { SurfaceOpener } from '../../shared/ui/surface/surface-types';
import { KeyboardShortcuts } from './keyboard-shortcuts';
import { SURFACE_OPENER } from './shell-sources';
import { ShellSearch } from './shell-search';
import { ShortcutsSetting } from './shortcuts-setting';

describe('KeyboardShortcuts', () => {
  const navigate = vi.fn(() => Promise.resolve(true));
  const open = vi.fn(() => ({ closed: new Promise<undefined>(() => {}), close: () => {} }));

  let field: HTMLInputElement;
  let stop: () => void;

  beforeEach(() => {
    vi.useFakeTimers();
    localStorage.clear();
    navigate.mockClear();
    open.mockClear();
    TestBed.configureTestingModule({
      providers: [
        { provide: Router, useValue: { navigateByUrl: navigate, url: '/' } },
        { provide: SURFACE_OPENER, useValue: { open } as unknown as SurfaceOpener },
      ],
    });
    stop = TestBed.inject(KeyboardShortcuts).listen();
    field = document.body.appendChild(document.createElement('input'));
  });

  afterEach(() => {
    stop();
    document.body.innerHTML = '';
    vi.useRealTimers();
  });

  function press(key: string, target: Element = document.body, init: KeyboardEventInit = {}) {
    target.dispatchEvent(
      new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true, ...init }),
    );
  }

  it('goes to a destination with g and a letter', () => {
    press('g');
    press('f');

    expect(navigate).toHaveBeenCalledWith('/filament');
  });

  it('waits one second for the second key', () => {
    press('g');
    vi.advanceTimersByTime(1000);
    press('f');

    expect(navigate).not.toHaveBeenCalled();
  });

  it('is cancelled by another key', () => {
    press('g');
    press('x');
    press('f');

    expect(navigate).not.toHaveBeenCalled();
  });

  it('does nothing while typing, with a modifier or with a dialog open', () => {
    press('g', field);
    press('f', field);
    press('?', document.body, { ctrlKey: true });

    document.body.appendChild(document.createElement('div')).setAttribute('role', 'dialog');
    press('?');

    expect(navigate).not.toHaveBeenCalled();
    expect(open).not.toHaveBeenCalled();
  });

  it('puts the cursor in the search and selects what is there', () => {
    field.value = 'sleeve';
    TestBed.inject(ShellSearch).register(field);

    press('/');

    expect(document.activeElement).toBe(field);
    expect(field.selectionEnd).toBe(6);
  });

  it('opens the list with ?', () => {
    press('?', document.body, { shiftKey: true });

    expect(open).toHaveBeenCalledOnce();
  });

  it('does nothing when switched off, but the menu still opens the list', () => {
    TestBed.inject(ShortcutsSetting).set(false);

    press('?');
    press('g');
    press('f');

    expect(open).not.toHaveBeenCalled();
    expect(navigate).not.toHaveBeenCalled();

    TestBed.inject(KeyboardShortcuts).openList();

    expect(open).toHaveBeenCalledOnce();
  });
});
