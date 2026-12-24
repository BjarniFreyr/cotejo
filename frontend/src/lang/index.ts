import { Fragment, ReactNode, createElement } from 'react';
import { EN } from './en';

/**
 * The language of the interface. The texts are written in Portuguese where they are used, and `en.ts` has each of them in English:
 *
 *   tr`Lido em ${n} obras`      a text; the key in `en.ts` is `Lido em {0} obras`
 *   trn`Abra ${<b>isto</b>}`    the same, when what goes inside is not only text
 *
 * After `##` comes the sense of a word that has two in English, which is never shown: tr`de##autoria`.
 * `bun run lang` says what is missing in `en.ts`, and what nobody uses there any more.
 *
 * Who decides is the setting `language`, which the server knows too. Here it is kept in the browser, as it is needed before anything is asked,
 * and it is read only once: changing it opens the page again (`App.tsx`).
 */
export type Language = 'pt' | 'en';

const KEPT = 'cotejo.idioma';
const kept = localStorage.getItem(KEPT);
export const LANG: Language = kept === 'pt' || kept === 'en' ? kept : /^pt\b/i.test(navigator.language) ? 'pt' : 'en';
/** For numbers and dates. */
export const LOCALE = LANG === 'pt' ? 'pt-BR' : 'en-GB';
document.documentElement.lang = LANG === 'pt' ? 'pt-BR' : 'en';

/** Keeps the language, and opens this page and those of the other windows again if it is not the one they are in. */
export function keepLanguage(language: Language) {
  if (language === LANG) return;
  localStorage.setItem(KEPT, language);
  if (localStorage.getItem(KEPT) === language) location.reload();
}
addEventListener('storage', (e) => { if (e.key === KEPT && e.newValue && e.newValue !== LANG) location.reload(); });

type Said = [text: string, values: number[]]; // the pieces of text are divided by \0, and between them go these values
const known = new WeakMap<TemplateStringsArray, Said>();

function said(pieces: TemplateStringsArray): Said {
  let it = known.get(pieces);
  if (!it) {
    const key = pieces.reduce((all, piece, i) => `${all}{${i - 1}}${piece}`);
    let text = key;
    if (LANG === 'en') {
      const [, before, inside, after] = /^(\s*)([^]*?)(\s*)$/.exec(key)!;
      const english = EN[inside];
      if (english === undefined) console.warn(`Sem tradução: ${inside}`);
      else text = before + english + after;
    }
    const values: number[] = [];
    text = text.replace(/##[^{}]*$/, '').replace(/\{(\d+)\}/g, (_, n) => { values.push(Number(n)); return '\0'; });
    known.set(pieces, (it = [text, values]));
  }
  return it;
}

type Value = string | number | false | null | undefined;

export function tr(pieces: TemplateStringsArray, ...values: Value[]): string {
  const [text, order] = said(pieces);
  let i = 0;
  // As in JSX, what is false or null is not shown.
  return text.replace(/\0/g, () => { const v = values[order[i++]]; return v === false || v == null ? '' : String(v); });
}

export function trn(pieces: TemplateStringsArray, ...values: ReactNode[]): ReactNode {
  const [text, order] = said(pieces);
  return createElement(Fragment, null, ...text.split('\0').flatMap((piece, i) => (i ? [values[order[i - 1]], piece] : [piece])));
}
