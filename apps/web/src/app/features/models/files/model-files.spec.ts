import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { describe, expect, it, vi } from 'vitest';

import { Surfaces } from '../../../shared/ui/surface';
import { ModelFiles } from './model-files';

function dropOf(...names: string[]): Event {
  const event = new Event('drop', { bubbles: true, cancelable: true });
  const files = names.map((name) => new File(['x'], name));

  Object.defineProperty(event, 'dataTransfer', { value: { files, types: ['Files'] } });

  return event;
}

describe('dropping files on the page of a model', () => {
  it('opens a revision for files to print, and Add files for a mix', () => {
    const open = vi.fn();

    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: Surfaces, useValue: { open } },
      ],
    });

    const fixture = TestBed.createComponent(ModelFiles);

    fixture.componentRef.setInput('modelId', 'm1');
    fixture.componentRef.setInput('revisionId', null);
    fixture.detectChanges();
    TestBed.inject(HttpTestingController);

    document.body.dispatchEvent(dropOf('rail.stl', 'rail.3mf'));
    document.body.dispatchEvent(dropOf('rail.stl', 'photo.jpg'));

    const purposes = open.mock.calls.map(([, options]) => options.data.purpose);

    expect(purposes).toEqual(['revision', 'files']);
  });
});

it('keeps the HEIC file and retries a preview that failed to load', async () => {
  TestBed.configureTestingModule({
    providers: [
      provideHttpClient(),
      provideHttpClientTesting(),
      { provide: Surfaces, useValue: { open: vi.fn() } },
    ],
  });

  const fixture = TestBed.createComponent(ModelFiles);

  fixture.componentRef.setInput('modelId', 'm1');
  fixture.componentRef.setInput('revisionId', null);
  fixture.detectChanges();

  TestBed.inject(HttpTestingController)
    .expectOne('/api/v1/catalogue/models/m1/files')
    .flush({
      files: [
        {
          id: 'photo',
          name: 'clip.HEIC',
          kind: 'picture',
          size_bytes: 500,
          state: 'ready',
          project_of: [],
        },
      ],
      is_being_added: false,
    });

  await fixture.whenStable();
  fixture.detectChanges();

  const list = fixture.nativeElement as HTMLElement;
  const image = list.querySelector('img')!;

  expect(image.getAttribute('src')).toBe('/api/v1/library/files/photo/picture');

  image.dispatchEvent(new Event('error'));
  fixture.detectChanges();

  expect(list.querySelector('img')).toBeNull();
  expect(list.textContent).toContain('clip.HEIC');
  expect(list.textContent).toContain('The preview couldn’t load.');
  expect(list.querySelector('[aria-label="More for clip.HEIC"]')).not.toBeNull();

  list.querySelector<HTMLButtonElement>('[aria-label="Try again for clip.HEIC"]')!.click();
  fixture.detectChanges();

  const retried = list.querySelector('img');

  expect(retried?.getAttribute('src')).toBe('/api/v1/library/files/photo/picture');
  expect(list.textContent).not.toContain('The preview couldn’t load.');
});
