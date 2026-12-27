import { libraryLinks, printOffer } from './library-links';
import { model, standing } from './library-testing';

describe('the way to print a model', () => {
  beforeEach(() => {
    vi.spyOn(libraryLinks, 'printAgain').mockReturnValue('/again');
    vi.spyOn(libraryLinks, 'planPrint').mockReturnValue('/plan');
  });

  afterEach(() => vi.restoreAllMocks());

  it('plans a print until the model was printed, then prints it again', () => {
    expect(printOffer(model({ print_count: 0 }))).toEqual({ link: '/plan', words: 'Plan a print' });
    expect(printOffer(model({ print_count: 2 }))).toEqual({ link: '/again', words: 'Print again' });
  });

  it('leads to the page of a model without a file', () => {
    const empty = model({ print_count: 0, standing: standing({ has_file: false }) });

    expect(printOffer(empty)).toEqual({ link: `/models/${empty.id}`, words: 'Plan a print' });
  });

  it('offers nothing for several needed parts', () => {
    expect(printOffer(model({ standing: standing({ needed_parts: 2 }) }))).toBeNull();
  });
});
