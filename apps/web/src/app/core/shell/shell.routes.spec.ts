import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Title } from '@angular/platform-browser';
import { RouterOutlet, provideRouter, withComponentInputBinding } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { PageChrome } from './page-chrome';
import { shellRoutes } from './shell.routes';

@Component({ selector: 'app-host', imports: [RouterOutlet], template: '<router-outlet />' })
class Host {}

describe('shell routes', () => {
  async function open(url: string) {
    TestBed.configureTestingModule({
      providers: [
        provideRouter(
          [{ path: '', component: Host, children: shellRoutes }],
          withComponentInputBinding(),
        ),
      ],
    });
    const chrome = TestBed.inject(PageChrome);
    const harness = await RouterTestingHarness.create(url);

    harness.detectChanges();
    await harness.fixture.whenStable();

    return {
      page: chrome.page(),
      text: harness.fixture.nativeElement.textContent as string,
      title: TestBed.inject(Title).getTitle(),
    };
  }

  it('says that an empty destination is not built yet, with its own title', async () => {
    const { text, title, page } = await open('/filament');

    expect(text).toContain('isn’t built yet');
    expect(title).toBe('Filament, Filamentry');
    expect(page?.destination).toBe('filament');
  });

  it('opens the library at the root', async () => {
    expect((await open('/')).title).toBe('Library, Filamentry');
  });

  it('shows the not-found page for an unknown address', async () => {
    const { text, page } = await open('/no/such/page');

    expect(text).toContain('can’t find this page');
    expect(page?.destination).toBeUndefined();
  });
});
