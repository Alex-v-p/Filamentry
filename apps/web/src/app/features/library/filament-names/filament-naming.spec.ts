import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { fakeSaving } from '../../../core/saves/save-testing';
import { cleanUpPage, find, openPanes, settle } from '../../../shared/ui/surface/surface-testing';
import { answer, button, dialogText, press, setUpOrganise, type } from '../select/organise-testing';
import { FilamentNaming } from './filament-naming';

const PLATE = '/api/v1/imports/plates/plate-1';

const NAMES = `${PLATE}/filament-names`;

const plate = {
  total_grams: '12.50',
  channels: [{ channel: 2, material: 'PLA', colour_name: null, colour_hex: null, grams: '12.50' }],
};

describe('naming the filament of a plate', () => {
  let http: HttpTestingController;

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise(fakeSaving().providers);
  });

  afterEach(cleanUpPage);

  async function chooseBlack(): Promise<void> {
    TestBed.inject(FilamentNaming).open('plate-1', 'colour', 'Cable comb', find('#opener'));
    await answer(http, PLATE, plate);
    find('[role=radio]:nth-child(2)').click();
    await settle();
    await press('Save');
  }

  it('names the model that it asks about', async () => {
    TestBed.inject(FilamentNaming).open('plate-1', 'colour', 'Cable comb', find('#opener'));
    await answer(http, PLATE, plate);

    expect(dialogText()).toContain('Cable comb');
  });

  it('sends the chosen name with its code, and no grams', async () => {
    await chooseBlack();

    expect(http.expectOne(NAMES).request.body).toEqual({
      channels: [{ channel: 2, colour_name: 'Black', colour_hex: '#2A2D2B' }],
    });
  });

  it('keeps the dialog open while nothing is chosen', async () => {
    TestBed.inject(FilamentNaming).open('plate-1', 'material', 'Cable comb', find('#opener'));
    await answer(http, PLATE, { ...plate, channels: [] });
    await press('Save');

    expect(openPanes()).toHaveLength(1);
    expect(find('app-submit-summary').textContent).toContain('Enter at least one material.');
    http.expectNone(NAMES);

    await type('input[type=text]', 'PETG');
    await press('Save');

    expect(http.expectOne(NAMES).request.body).toEqual({
      channels: [{ channel: 1, material: 'PETG' }],
    });
  });

  it('saves one supplied material while the other channel stays unknown', async () => {
    TestBed.inject(FilamentNaming).open('plate-1', 'material', 'Cable comb', find('#opener'));
    const channel = { ...plate.channels[0], material: null };
    await answer(http, PLATE, {
      ...plate,
      channels: [
        { ...channel, channel: 1 },
        { ...channel, channel: 2 },
      ],
    });

    await type('app-filament-name-dialog input[type=text]', 'PETG');
    await press('Save');

    expect(http.expectOne(NAMES).request.body).toEqual({
      channels: [{ channel: 1, material: 'PETG' }],
    });
  });

  const refusal = (code: string, detail: string, status: number) => ({
    code,
    detail,
    status,
    about_key: true,
  });

  it('keeps the chosen values when the server refuses, for another try', async () => {
    await chooseBlack();
    await answer(http, NAMES, refusal('database_busy', 'The database is busy.', 503), 503);

    expect(dialogText()).toContain('The database is busy.');
    await press('Save');

    expect(http.expectOne(NAMES).request.body.channels[0].colour_name).toBe('Black');
  });

  it.each([
    ['named_by_file', 'The file already names this filament.'],
    ['no_estimate', 'This plate has no estimate yet.'],
  ])('offers no second try after %s', async (code, detail) => {
    await chooseBlack();
    await answer(http, NAMES, refusal(code, detail, 409), 409);

    expect(dialogText()).toContain(detail);
    expect(() => button('Save')).toThrow();
    http.expectNone(NAMES);
  });

  it('asks before closing with a choice that isn’t saved', async () => {
    TestBed.inject(FilamentNaming).open('plate-1', 'colour', 'Cable comb', find('#opener'));
    await answer(http, PLATE, plate);
    find('[role=radio]:nth-child(2)').click();
    await settle();
    await press('Cancel');

    expect(dialogText()).toContain('Leave without saving?');
  });

  it('reads the plate again after it didn’t load', async () => {
    TestBed.inject(FilamentNaming).open('plate-1', 'colour', 'Cable comb', find('#opener'));
    await answer(http, PLATE, refusal('database_busy', 'The database is busy.', 503), 503);
    await press('Try again');
    await answer(http, PLATE, plate);

    expect(openPanes()).toHaveLength(1);
    expect(document.querySelectorAll('[role=radiogroup]')).toHaveLength(1);
  });

  it('asks only for filaments that are used or may be', async () => {
    const channel = (number: number, grams: string | null) => ({
      channel: number,
      material: 'PLA',
      colour_name: null,
      colour_hex: null,
      grams,
    });

    TestBed.inject(FilamentNaming).open('plate-1', 'colour', 'Cable comb', find('#opener'));
    await answer(http, PLATE, {
      ...plate,
      channels: [channel(1, '12.50'), channel(2, '0.00'), channel(3, null)],
    });

    expect(document.querySelectorAll('[role=radiogroup]')).toHaveLength(2);
  });

  it('can’t save a name for a plate without any figure', async () => {
    TestBed.inject(FilamentNaming).open('plate-1', 'colour', 'Cable comb', find('#opener'));
    await answer(http, PLATE, { total_grams: null, channels: [] });

    expect(document.querySelectorAll('[role=radiogroup]')).toHaveLength(0);
    expect(() => button('Save')).toThrow();
    expect(dialogText()).toContain('This plate has no estimate yet.');
    http.expectNone(NAMES);
  });

  async function open(fact: 'colour' | 'material' = 'colour'): Promise<void> {
    TestBed.inject(FilamentNaming).open('plate-1', fact, 'Cable comb', find('#opener'));
    await answer(http, PLATE, plate);
  }

  const code = 'input[id$="-code"]';

  it('sends nothing with a code that can’t be read after a chosen colour', async () => {
    await open();
    find('[role=radio]:nth-child(2)').click();
    await settle();
    await type(code, '#2F5G');
    await press('Save');

    http.expectNone(NAMES);
    expect(openPanes()).toHaveLength(1);
  });

  it('asks before closing with only text that can’t be read', async () => {
    await open();
    await type(code, '#2F5G');
    await press('Cancel');

    expect(dialogText()).toContain('Leave without saving?');
  });

  it('checks the original key after a reload without sending another write', async () => {
    await chooseBlack();
    const first = http.expectOne(NAMES);
    first.error(new ProgressEvent('error'));
    await settle();

    // A page that goes doesn't get to clean up: only what the browser kept is left.
    const kept = { ...sessionStorage };

    cleanUpPage();
    sessionStorage.clear();
    Object.entries(kept).forEach(([key, value]) => sessionStorage.setItem(key, String(value)));
    const { lookUps, providers } = fakeSaving();
    http = await setUpOrganise(providers);

    // The plate hasn't loaded yet.
    TestBed.inject(FilamentNaming).open('plate-1', 'colour', 'Cable comb', find('#opener'));
    await settle();
    await press('Check again');

    expect(lookUps.asked).toContain(first.request.headers.get('Idempotency-Key'));
    expect(first.request.body.channels[0].colour_name).toBe('Black');
    http.expectNone(NAMES);
  });
});
