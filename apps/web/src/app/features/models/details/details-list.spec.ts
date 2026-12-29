import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { afterEach, describe, expect, it } from 'vitest';

import type { ModelPageView } from '../data/model-types';
import { openStore, pageOf, settle } from '../testing/model-testing';
import { DetailsList } from './details-list';

describe('the size in the details', () => {
  afterEach(() => TestBed.resetTestingModule());

  async function show(page: ModelPageView): Promise<string> {
    await openStore(page, undefined, [provideRouter([])]);

    const fixture = TestBed.createComponent(DetailsList);

    await settle();

    return fixture.nativeElement.textContent;
  }

  it('can be entered for a model without a revision', async () => {
    expect(await show(pageOf({}, [], { shown: null, size: null }))).toContain('Enter size');
  });

  it('is not asked for a model with several parts, whose revisions have their own', async () => {
    expect(await show(pageOf({}, undefined, { shown: null, size: null }))).not.toContain(
      'Enter size',
    );
  });
});
