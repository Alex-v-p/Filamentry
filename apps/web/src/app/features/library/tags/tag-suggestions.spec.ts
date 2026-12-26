import { splitTyped, tagSuggestions } from './tag-suggestions';

const tag = (name: string) => ({
  id: name,
  name,
  version: 1,
  models: 1,
  added_by: 'you' as const,
  is_sample: false,
});

const tags = [tag('two halves'), tag('cable'), tag('two plates')];

const namesFor = (typed: string, added: string[] = []) =>
  tagSuggestions(typed, tags, added).map((suggestion) => suggestion.name);

describe('tag suggestions', () => {
  it('offers the existing tags first and then the typed word', () => {
    expect(namesFor('two')).toEqual(['two halves', 'two plates', 'two']);
  });

  it('does not offer to add a tag that exists, also with other capitals', () => {
    expect(namesFor('Cable')).toEqual(['cable']);
  });

  it('leaves out what is added already', () => {
    expect(namesFor('two', ['two halves'])).toEqual(['two plates', 'two']);
  });

  it('adds both words of a pasted "a, b"', () => {
    expect(splitTyped('a, b,')).toEqual({ words: ['a', 'b'], rest: '' });
  });
});
