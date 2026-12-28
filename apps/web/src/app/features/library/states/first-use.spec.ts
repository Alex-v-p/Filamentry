import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { libraryLinks } from '../data/library-links';
import { FirstUse } from './first-use';

describe('the library before the first model', () => {
  // Only the links that these tests change: others are worked out and can't be set.
  const { addModel, saveLink, watchFolder } = libraryLinks;
  const links = { addModel, saveLink, watchFolder };

  beforeEach(() => {
    Object.assign(libraryLinks, { addModel: null, saveLink: null, watchFolder: null });
  });

  afterEach(() => {
    Object.assign(libraryLinks, links);
  });

  async function open(): Promise<HTMLElement> {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });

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

  it('leads to the pages for files, a link and a folder', async () => {
    Object.assign(libraryLinks, links);

    const page = await open();
    const ways = [...page.querySelectorAll('a')].map((link) => link.getAttribute('href'));

    expect(ways).toEqual(['/add', '/add/link', '/folders/new']);
  });
});
