import { Component, effect } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { SessionCache } from '../../../core/data/session-cache';
import { rememberPlace } from './focus-return';
import { OpenSurface, injectSurface } from './open-surface';
import { SurfaceKind, SurfaceOptions } from './surface-types';
import {
  TestForm,
  TestText,
  cleanUpPage,
  find,
  openPanes,
  press,
  setUpSurfaces,
  settle,
} from './surface-testing';
import { Surfaces } from './surfaces';

async function openForm(
  kind: SurfaceKind,
  setUp: { phone?: boolean } = {},
  options: Partial<SurfaceOptions<unknown>> = {},
) {
  const page = await setUpSurfaces(setUp);
  const surfaces = TestBed.inject(Surfaces);

  page.opener.focus();

  const ref = surfaces.open<TestForm, unknown, string>(TestForm, {
    kind,
    title: 'Weigh a spool',
    origin: page.opener,
    ...options,
  }) as OpenSurface<unknown, string>;

  await settle();

  return { ...page, surfaces, ref };
}

async function changeWeight(): Promise<void> {
  const field = find('.weight') as HTMLInputElement;

  field.focus();
  field.value = '360';
  field.dispatchEvent(new Event('input'));
  await settle();
}

/** Finds out while it is first drawn that it has nothing to show. */
@Component({ selector: 'app-test-closes-itself', template: 'Nothing' })
class ClosesItself {
  constructor() {
    const surface = injectSurface();

    effect(() => surface.close());
  }
}

afterEach(() => {
  vi.useRealTimers();
  cleanUpPage();
});

describe('content that closes itself while it is first drawn', () => {
  it('leaves nothing on the screen and gives the focus back', async () => {
    const { opener } = await setUpSurfaces();

    opener.focus();

    const ref = TestBed.inject(Surfaces).open(ClosesItself, {
      kind: 'dialog',
      title: 'Gone',
      origin: opener,
    });

    await settle();

    expect(openPanes()).toHaveLength(0);
    expect(document.querySelector('.veil')).toBeNull();
    expect(document.activeElement).toBe(opener);
    await expect(ref.closed).resolves.toBeUndefined();
  });
});

describe('a full page on a phone', () => {
  it('reaches the edge once the phone tabs are gone', async () => {
    const tabs = document.createElement('nav');

    tabs.className = 'tabs';
    tabs.getBoundingClientRect = () => ({ height: 75 }) as DOMRect;
    document.body.append(tabs);

    const { surfaces } = await openForm('drawer', { phone: true });
    const [pane] = openPanes();

    expect(pane.style.height).toBe('calc(100% - 75px)');

    tabs.remove();
    surfaces.fitPages();
    await settle();

    expect(pane.style.height).toContain(' 0px');
  });
});

describe('Escape and a click outside', () => {
  it.each<[SurfaceKind, boolean]>([
    ['menu', false],
    ['popover', false],
    ['list', false],
    ['drawer', false],
    ['dialog', false],
    ['menu', true],
    ['popover', true],
    ['list', true],
    ['drawer', true],
    ['dialog', true],
  ])('close a %s without a result and give the focus back (phone: %s)', async (kind, phone) => {
    const { opener, ref } = await openForm(kind, { phone });

    press('Escape');
    await settle();

    expect(openPanes()).toHaveLength(0);
    expect(document.activeElement).toBe(opener);
    await expect(ref.closed).resolves.toBeUndefined();

    TestBed.inject(Surfaces).open(TestForm, { kind, title: 'Again', origin: opener });
    await settle();
    document.body.click();
    await settle();

    expect(openPanes()).toHaveLength(0);
    expect(document.activeElement).toBe(opener);
  });

  it('keeps Escape away from the page behind it', async () => {
    await openForm('menu');

    const onPage = vi.fn();

    document.addEventListener('keydown', onPage);
    press('Escape');
    document.removeEventListener('keydown', onPage);

    expect(onPage).not.toHaveBeenCalled();
  });

  it('does nothing outside while deleting or leaving is asked', async () => {
    await openForm('dialog', {}, { ignoreOutsideClick: true });

    document.body.click();
    await settle();
    expect(openPanes()).toHaveLength(1);

    press('Escape');
    await settle();
    expect(openPanes()).toHaveLength(0);
  });

  it('leaves the focus on another field that was clicked', async () => {
    await openForm('popover');

    find('#after').focus();
    find('#after').click();
    await settle();

    expect(document.activeElement).toBe(find('#after'));
  });

  it('closes with a click on its own button instead of opening again', async () => {
    const { opener, surfaces } = await openForm('menu');
    const reopen = vi.fn(() => surfaces.open(TestForm, { kind: 'menu', title: 'Again' }));

    opener.addEventListener('click', reopen);
    find('#opener-text').click();
    await settle();

    expect(reopen).not.toHaveBeenCalled();
    expect(openPanes()).toHaveLength(0);
  });

  it('asks canClose first', async () => {
    let mayClose = false;

    await openForm('drawer', {}, { canClose: () => mayClose });

    press('Escape');
    expect(openPanes()).toHaveLength(1);

    mayClose = true;
    press('Escape');
    expect(openPanes()).toHaveLength(0);
  });
});

describe('the focus on opening', () => {
  it.each<SurfaceKind>(['popover', 'drawer', 'dialog'])(
    'goes to the first field of a %s',
    async (kind) => {
      await openForm(kind);

      expect(document.activeElement).toBe(find('.weight'));
    },
  );

  it.each<[SurfaceKind, string]>([
    ['dialog', '.main'],
    ['drawer', '[data-surface-title]'],
    ['popover', '.main'],
  ])('without a field in a %s goes to %s', async (kind, target) => {
    const { opener } = await setUpSurfaces();

    TestBed.inject(Surfaces).open(TestText, { kind, title: 'Text', origin: opener });
    await settle();

    expect(document.activeElement).toBe(find(target));
  });
});

describe('one surface at a time', () => {
  it('closes the first when a second one opens', async () => {
    const { surfaces, ref } = await openForm('popover');
    const other = find('#after');

    surfaces.open(TestForm, { kind: 'menu', title: 'Colour', origin: other });
    await settle();

    expect(openPanes()).toHaveLength(1);
    await expect(ref.closed).resolves.toBeUndefined();

    press('Escape');
    await settle();
    expect(document.activeElement).toBe(other);
  });

  it('keeps a drawer open under the pick list of its field, and Escape closes the list first', async () => {
    const { surfaces, opener } = await openForm('drawer');
    const field = find('.field');

    field.focus();
    surfaces.open(TestForm, { kind: 'list', title: 'Material', origin: field });
    await settle();
    expect(openPanes()).toHaveLength(2);

    press('Escape');
    await settle();
    expect(openPanes()).toHaveLength(1);
    expect(document.activeElement).toBe(field);

    press('Escape');
    await settle();
    expect(openPanes()).toHaveLength(0);
    expect(document.activeElement).toBe(opener);
  });

  it('closes only the list with a click outside both', async () => {
    const { surfaces } = await openForm('drawer');

    surfaces.open(TestForm, { kind: 'list', title: 'Material', origin: find('.field') });
    await settle();
    document.body.click();
    await settle();

    expect(openPanes()).toHaveLength(1);
  });

  it('returns the focus to the page when the control was inside the closed surface', async () => {
    const { surfaces, opener } = await openForm('popover');

    surfaces.open(TestForm, { kind: 'dialog', title: 'New', origin: find('.field') });
    await settle();
    expect(openPanes()).toHaveLength(1);

    press('Escape');
    await settle();
    expect(document.activeElement).toBe(opener);
  });

  it('takes the pick list away together with its drawer', async () => {
    const { surfaces, ref, opener } = await openForm('drawer');

    surfaces.open(TestForm, { kind: 'list', title: 'Material', origin: find('.field') });
    await settle();
    ref.close('saved');
    await settle();

    expect(openPanes()).toHaveLength(0);
    expect(document.activeElement).toBe(opener);
    await expect(ref.closed).resolves.toBe('saved');
  });
});

describe('a second surface over one that may not close', () => {
  it('waits behind the question over unsaved changes, and is dropped by Keep editing', async () => {
    const { surfaces, ref } = await openForm('drawer');

    await changeWeight();

    const second = surfaces.open(TestText, {
      kind: 'dialog',
      title: 'New',
      origin: find('.field'),
    });

    await settle();
    expect(document.querySelector('app-test-text')).toBeNull();
    expect((find('.weight') as HTMLInputElement).value).toBe('360');
    expect(document.activeElement).toBe(find('[data-surface-keep]'));

    // Again while the question stands: it stays.
    surfaces.open(TestText, { kind: 'menu', title: 'More', origin: find('.field') });
    await settle();
    expect(openPanes()).toHaveLength(1);
    expect(find('[data-surface-keep]')).toBeTruthy();

    find('[data-surface-keep]').click();
    await settle();

    await expect(second.closed).resolves.toBeUndefined();
    expect(document.querySelector('app-test-text')).toBeNull();
    ref.close();
  });

  it('opens what was asked for once the changes are discarded', async () => {
    const { surfaces } = await openForm('drawer');

    await changeWeight();
    surfaces.open(TestText, { kind: 'dialog', title: 'New', origin: find('.field') });
    await settle();
    (find('[data-surface-keep]').nextElementSibling as HTMLElement).click();
    await settle();

    expect(openPanes()).toHaveLength(1);
    expect(document.querySelector('app-test-text')).not.toBeNull();
  });

  it('doesn’t open while the first is being saved', async () => {
    const { surfaces, ref } = await openForm('drawer');
    const field = find('.field');

    surfaces.open(TestForm, { kind: 'list', title: 'Material', origin: field });
    await settle();
    ref.setSaving(true);
    surfaces.open(TestText, { kind: 'dialog', title: 'New' });
    await settle();

    expect(openPanes()).toHaveLength(1);
    expect(document.activeElement).toBe(field);

    ref.close('saved');
    await expect(ref.closed).resolves.toBe('saved');
  });

  describe('with a question that a late answer brings', () => {
    const askLate = (surfaces: Surfaces, title = 'Move it?') =>
      surfaces.open(TestText, { kind: 'dialog', title, waitsForRoom: true });

    it('waits until the save is done and the first has closed', async () => {
      const { surfaces, ref } = await openForm('drawer');

      ref.setSaving(true);

      const question = askLate(surfaces);

      await settle();
      expect(document.querySelector('app-test-text')).toBeNull();
      expect(question.isOpen()).toBe(true);

      ref.close('saved');
      await settle();
      expect(openPanes()).toHaveLength(1);
      expect(document.querySelector('app-test-text')).not.toBeNull();
    });

    it('waits when the owner keeps editing', async () => {
      const { surfaces, ref } = await openForm('drawer');

      await changeWeight();
      askLate(surfaces);
      await settle();
      find('[data-surface-keep]').click();
      await settle();
      expect(document.querySelector('app-test-text')).toBeNull();
      expect((find('.weight') as HTMLInputElement).value).toBe('360');

      ref.close('saved');
      await settle();
      expect(document.querySelector('app-test-text')).not.toBeNull();
    });

    it('asks one after the other', async () => {
      const { surfaces } = await openForm('drawer');
      const first = askLate(surfaces, 'First?');

      await settle();
      askLate(surfaces, 'Second?');
      await settle();
      expect(openPanes()).toHaveLength(1);
      expect(openPanes()[0].textContent).toContain('First?');

      first.close();
      await settle();
      expect(openPanes()).toHaveLength(1);
      expect(openPanes()[0].textContent).toContain('Second?');
    });

    it('is let go when the owner signs out', async () => {
      const { surfaces, ref } = await openForm('drawer');

      ref.setSaving(true);

      const question = askLate(surfaces);

      TestBed.inject(SessionCache).clear();
      ref.close();
      await settle();

      expect(openPanes()).toHaveLength(0);
      await expect(question.closed).resolves.toBeUndefined();
    });
  });

  it.each([false, true])(
    'a dialog that keeps what is below leaves a half-filled form alone (phone: %s)',
    async (phone) => {
      const { surfaces } = await openForm('drawer', { phone });

      await changeWeight();

      const drawer = openPanes()[0];

      surfaces.open(TestText, { kind: 'dialog', title: 'Sign in', keepsBelow: true });
      await settle();
      expect(openPanes()).toHaveLength(2);
      expect(drawer.closest('[inert]')).not.toBeNull();

      press('Escape');
      await settle();
      expect(openPanes()).toEqual([drawer]);
      expect(drawer.closest('[inert]')).toBeNull();
      expect(document.querySelector('[data-surface-keep]')).toBeNull();
      expect(document.activeElement).toBe(find('.weight'));
      expect((find('.weight') as HTMLInputElement).value).toBe('360');
    },
  );

  it('a dialog that came in between stays when the form below closes', async () => {
    const { surfaces, ref } = await openForm('drawer');

    surfaces.open(TestText, { kind: 'dialog', title: 'Sign in', keepsBelow: true });
    await settle();
    ref.close('saved');
    await settle();

    expect(openPanes()).toHaveLength(1);
    expect(document.activeElement).toBe(find('.main'));
  });
});

describe('while saving', () => {
  it('nothing closes the surface until there is an answer', async () => {
    const { ref } = await openForm('drawer');

    ref.setSaving(true);
    press('Escape');
    document.body.click();
    find('.cancel').click();
    expect(openPanes()).toHaveLength(1);

    ref.setSaving(false);
    press('Escape');
    expect(openPanes()).toHaveLength(0);
  });

  it('lets go after 15 s without an answer', async () => {
    const { ref } = await openForm('drawer');

    vi.useFakeTimers();
    ref.setSaving(true);

    vi.advanceTimersByTime(14_999);
    press('Escape');
    expect(openPanes()).toHaveLength(1);

    vi.advanceTimersByTime(1);
    expect(ref.saving()).toBe(false);
    press('Escape');
    expect(openPanes()).toHaveLength(0);
  });
});

describe('the page behind', () => {
  it.each<[SurfaceKind, boolean, boolean]>([
    ['menu', false, false],
    ['popover', false, false],
    ['drawer', false, true],
    ['dialog', false, true],
    ['menu', true, true],
    ['drawer', true, true],
  ])('of a %s (phone: %s) is out of reach: %s', async (kind, phone, isLocked) => {
    const { page } = await openForm(kind, { phone });

    expect(page.hasAttribute('inert')).toBe(isLocked);

    press('Escape');
    await settle();
    expect(page.hasAttribute('inert')).toBe(false);
  });

  it('leaves the phone tabs usable beside a full page, but not beside a sheet', async () => {
    const { opener, surfaces } = await openForm('drawer', { phone: true });
    const tabs = document.createElement('nav');

    tabs.className = 'tabs';
    document.body.append(tabs);

    surfaces.open(TestForm, { kind: 'drawer', title: 'Weigh', origin: opener });
    expect(tabs.hasAttribute('inert')).toBe(false);

    surfaces.open(TestForm, { kind: 'dialog', title: 'New', origin: opener });
    expect(tabs.hasAttribute('inert')).toBe(true);
  });

  it('Tab goes round inside', async () => {
    await openForm('dialog');

    const [start, end] = document.querySelectorAll<HTMLElement>('.cdk-focus-trap-anchor');

    end.focus();
    expect(document.activeElement).toBe(find('.weight'));

    start.focus();
    expect(document.activeElement).toBe(find('.save'));
  });

  it('Tab in a menu closes it, with the focus on its button so that the next control follows', async () => {
    const { opener } = await openForm('menu');
    const event = press('Tab');

    expect(openPanes()).toHaveLength(0);
    expect(document.activeElement).toBe(opener);
    expect(event.defaultPrevented).toBe(false);
  });
});

describe('crossing 900 px while open', () => {
  it('keeps the content, what was typed and the focus', async () => {
    const { ref, setPhone } = await openForm('popover');
    const field = find('.save');

    await changeWeight();
    field.focus();

    await setPhone(true);
    expect(ref.form()).toBe('sheet');
    expect((find('.weight') as HTMLInputElement).value).toBe('360');
    expect(find('.save')).toBe(field);
    expect(document.activeElement).toBe(field);

    await setPhone(false);
    expect(ref.form()).toBe('popover');
    expect(openPanes()).toHaveLength(1);
  });

  it('turns a drawer into a full page', async () => {
    const { ref, setPhone } = await openForm('drawer');

    await setPhone(true);

    expect(ref.form()).toBe('page');
  });
});

describe('closing with changes', () => {
  it('asks in place of the buttons, and Keep editing goes back to the last field', async () => {
    const { ref } = await openForm('drawer');

    await changeWeight();
    press('Escape');
    await settle();

    expect(openPanes()).toHaveLength(1);
    expect(document.querySelector('.save')).toBeNull();

    const keep = find('[data-surface-keep]');

    expect(document.activeElement).toBe(keep);

    keep.click();
    await settle();

    expect(document.activeElement).toBe(find('.weight'));
    expect((find('.weight') as HTMLInputElement).value).toBe('360');
    expect(find('.save')).toBeTruthy();
    expect(ref.saving()).toBe(false);
  });

  it('asks for a click outside too, and a second one changes nothing', async () => {
    await openForm('drawer');
    await changeWeight();

    document.body.click();
    await settle();
    document.body.click();
    await settle();

    expect(find('[data-surface-keep]')).toBeTruthy();
  });

  it('Escape on the question means Keep editing', async () => {
    await openForm('drawer');
    await changeWeight();

    press('Escape');
    await settle();
    press('Escape');
    await settle();

    expect(document.activeElement).toBe(find('.weight'));
  });

  it('Discard closes without a result and returns to the opening button', async () => {
    const { ref, opener } = await openForm('drawer');

    await changeWeight();
    find('.cancel').click();
    await settle();
    (find('[data-surface-keep]').nextElementSibling as HTMLElement).click();
    await settle();

    await expect(ref.closed).resolves.toBeUndefined();
    expect(document.activeElement).toBe(opener);
  });

  it('does not ask when the old value is back', async () => {
    await openForm('drawer');
    await changeWeight();

    const field = find('.weight') as HTMLInputElement;

    field.value = '356';
    field.dispatchEvent(new Event('input'));
    await settle();
    press('Escape');

    expect(openPanes()).toHaveLength(0);
  });
});

describe('the question in a dialog or sheet', () => {
  it.each<[SurfaceKind, boolean]>([
    ['dialog', false],
    ['popover', false],
    ['dialog', true],
  ])(
    'covers the content of a %s, and Keep editing shows it as it was (phone: %s)',
    async (kind, phone) => {
      await openForm(kind, { phone });
      await changeWeight();

      press('Escape');
      await settle();

      expect(find('.weight').closest<HTMLElement>('[style*="display: none"]')).not.toBeNull();

      find('[data-surface-keep]').click();
      await settle();

      expect(find('.weight').closest('[style*="display: none"]')).toBeNull();
      expect((find('.weight') as HTMLInputElement).value).toBe('360');
      expect(document.activeElement).toBe(find('.weight'));
    },
  );

  it('asks in a sheet over a drawer that is a full page', async () => {
    await openForm('drawer', { phone: true });
    await changeWeight();

    press('Escape');
    await settle();

    expect(find('[role="alertdialog"] [data-surface-keep]')).toBeTruthy();
  });

  it('typing in a field of a drawer means Keep editing', async () => {
    await openForm('drawer');
    await changeWeight();
    press('Escape');
    await settle();

    // As a browser sends it: up through the frame.
    find('.weight').dispatchEvent(new Event('input', { bubbles: true }));
    await settle();

    expect(document.querySelector('[data-surface-keep]')).toBeNull();
    expect(find('.save')).toBeTruthy();
  });
});

describe('dragging a sheet down', () => {
  function drag(distance: number): void {
    const sheet = find('app-surface-frame');

    // No real pointer is down here, so there is none to capture.
    sheet.setPointerCapture = () => undefined;

    const event = (type: string, clientY: number) =>
      sheet.dispatchEvent(new PointerEvent(type, { clientY, isPrimary: true, bubbles: true }));

    event('pointerdown', 10);
    event('pointermove', 10 + distance);
    event('pointerup', 10 + distance);
  }

  it('closes it from far enough, also when a click outside does nothing', async () => {
    await openForm('dialog', { phone: true }, { ignoreOutsideClick: true });

    drag(30);
    expect(openPanes()).toHaveLength(1);

    drag(200);
    expect(openPanes()).toHaveLength(0);
  });

  it('does nothing on a wide window', async () => {
    await openForm('dialog');

    drag(200);

    expect(openPanes()).toHaveLength(1);
  });
});

describe('the focus when the control is gone', () => {
  function showList(): HTMLElement[] {
    const list = document.createElement('main');

    list.innerHTML = `
      <h2>Archived models</h2>
      <ul>
        <li><button>One</button></li>
        <li><button>Two</button></li>
        <li><button>Three</button></li>
      </ul>
    `;
    document.body.append(list);

    return [...list.querySelectorAll('button')];
  }

  const text = () => document.activeElement?.textContent;

  it('goes to the next row, else the previous row, else the list title', () => {
    const [one, two, three] = showList();
    const place = rememberPlace(two);

    two.closest('li')!.remove();
    place.restore();
    expect(text()).toBe('Three');

    three.closest('li')!.remove();
    place.restore();
    expect(text()).toBe('One');

    one.closest('li')!.remove();
    place.restore();
    expect(text()).toBe('Archived models');
  });

  it('moves on when the row disappears a moment after closing', async () => {
    const [, two] = showList();

    rememberPlace(two).restore();
    expect(text()).toBe('Two');

    two.closest('li')!.remove();
    await settle();
    expect(text()).toBe('Three');
  });

  it('leaves a focus that went elsewhere alone', async () => {
    const [one, two] = showList();

    rememberPlace(two).restore();
    one.focus();
    two.closest('li')!.remove();
    await settle();

    expect(text()).toBe('One');
  });
});
