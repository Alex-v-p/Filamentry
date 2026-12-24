import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { libraryLinks } from '../data/library-links';
import { FirstUse } from './first-use';

describe('the library before the first model', () => {
  afterEach(() => {
    libraryLinks.addModel = null;
  });

  async function open(): Promise<HTMLElement> {
    TestBed.configureTestingModule({ providers: [provideRouter([])] });

    const fixture = TestBed.createComponent(FirstUse);

    await fixture.whenStable();

    return fixture.nativeElement;
  }

  it('offers nothing to press while no page to start on exists', async () => {
    const page = await open();

    expect(page.querySelectorAll('a, button')).toHaveLength(0);
  });

  it('shows a way to start as soon as its page exists', async () => {
    libraryLinks.addModel = '/add';

    const page = await open();
    const ways = [...page.querySelectorAll('a')].map((link) => link.getAttribute('href'));

    expect(ways).toEqual(['/add']);
  });
});
