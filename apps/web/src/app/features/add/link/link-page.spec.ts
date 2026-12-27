import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';

import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { answer, press, setUpOrganise, type } from '../../library/select/organise-testing';
import { LinkPage } from './link-page';

const CHECK = '/api/v1/library/links/check';

describe('LinkPage', () => {
  let http: HttpTestingController;

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise();
    vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true);

    const fixture = TestBed.createComponent(LinkPage);

    document.querySelector('main')!.append(fixture.nativeElement);
    await settle();
  });

  afterEach(cleanUpPage);

  async function typeAddress(address: string, matches: unknown[] = []): Promise<void> {
    await type('input[inputmode="url"]', address);
    document.querySelector('input[inputmode="url"]')!.dispatchEvent(new Event('blur'));
    await answer(http, CHECK, { matches });
  }

  it('saves the link as a model and never opens the address', async () => {
    await typeAddress('example.invalid/headset-stand');
    await press('Save link');

    const request = http.expectOne('/api/v1/library/models');

    expect(request.request.body).toMatchObject({
      name: 'Headset stand',
      source_url: 'https://example.invalid/headset-stand',
    });
    request.flush({ model_id: 'model', part_id: 'part', same_link: [] });
    await settle();

    expect(TestBed.inject(Router).navigateByUrl).toHaveBeenCalledWith('/models/model');
    http.verify();
  });

  it('warns about a known link and can still save it', async () => {
    await typeAddress('https://example.invalid/guard', [
      { model_id: 'fan', model_name: 'Fan guard' },
    ]);

    expect(document.body.textContent).toContain('Fan guard has this link already');

    await press('Save it again anyway');

    http.expectOne('/api/v1/library/models');
  });
});
