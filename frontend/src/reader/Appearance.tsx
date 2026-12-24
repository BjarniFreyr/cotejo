import { CSSProperties, useEffect, useRef, useState } from 'react';
import { tr } from '../lang';

interface Theme {
  label: string;
  /** Behind the pages of a PDF. */
  desk?: string;
  /** A page of a PDF: the colours it has while the image is on its way, and what is done to the image, and only to it. */
  paper: string;
  ink: string;
  image?: CSSProperties;
  /** How the highlights are laid over the page: they darken a white paper, and on a dark one they would vanish if they did not lighten it. */
  blend: 'multiply' | 'screen';
  /** An EPUB is text of ours, so it takes the colours directly, with those of the buttons and links in it. */
  text?: CSSProperties;
  /** Dark letters on light paper, in an EPUB. */
  light?: boolean;
}

const palette = (background: string, color: string, [accent, muted, line, raised]: string[], colorScheme = 'dark') =>
  ({ background, color, colorScheme, '--color-accent': accent, '--color-muted': muted, '--color-line': line, '--color-raised': raised }) as CSSProperties;

export const THEMES = {
  original: { label: 'Original', paper: '#fff', ink: '#000', blend: 'multiply' },
  // The page is multiplied by the colour of the paper: `sepia()` alone leaves white almost white, and pales the letters.
  sepia: { label: tr`Sépia`, paper: '#f4ecd8', ink: '#3a2e1f', image: { mixBlendMode: 'multiply' }, blend: 'multiply', light: true, text: palette('#f4ecd8', '#3a2e1f', ['#1d5fb8', '#6b5b43', '#d3c5a3', '#e9dec3'], 'light') },
  dark: { label: tr`Escuro`, paper: '#1f1f1f', ink: '#e0e0e0', image: { filter: 'invert(0.88) hue-rotate(180deg)' }, blend: 'screen', text: palette('#1f1f1f', '#dcdcdc', ['#7ab3ff', '#a8a8a8', '#404040', '#2c2c2c']) },
  black: { label: tr`Preto`, desk: '#000', paper: '#000', ink: '#fff', image: { filter: 'invert(1) hue-rotate(180deg)' }, blend: 'screen', text: palette('#000', '#d2d2d2', ['#7ab3ff', '#a0a0a0', '#333', '#161616']) },
} satisfies Record<string, Theme> as Record<'original' | 'sepia' | 'dark' | 'black', Theme>;

export const LEADINGS = { close: { label: tr`Compacta`, height: 1.45 }, usual: { label: 'Normal', height: 1.65 }, open: { label: tr`Ampla`, height: 1.95 } };
export const WIDTHS = { narrow: { label: tr`Estreita`, rem: 34 }, usual: { label: tr`Média`, rem: 44 }, wide: { label: tr`Larga`, rem: 58 } };
export const FONTS = { serif: { label: tr`Com serifa`, family: 'Georgia, serif' }, sans: { label: tr`Sem serifa`, family: 'var(--font-sans)' } };

export interface Look { theme: keyof typeof THEMES; leading: keyof typeof LEADINGS; width: keyof typeof WIDTHS; font: keyof typeof FONTS }
const USUAL: Look = { theme: 'original', leading: 'usual', width: 'usual', font: 'serif' };
const CHOICES: { [K in keyof Look]: Record<Look[K], { label: string }> } = { theme: THEMES, leading: LEADINGS, width: WIDTHS, font: FONTS };
const LOOK = 'cotejo.aparencia';

/** How the documents look, in both views of the Reader. */
export function useLook() {
  const [look, setLook] = useState<Look>(() => {
    try {
      const saved = Object.entries(JSON.parse(localStorage.getItem(LOOK) ?? '{}')).filter(([k, v]) => Object.hasOwn(CHOICES, k) && Object.hasOwn(CHOICES[k as keyof Look], String(v)));
      return { ...USUAL, ...Object.fromEntries(saved) };
    } catch {
      return USUAL;
    }
  });
  const change = (patch: Partial<Look>) => {
    const next = { ...look, ...patch };
    localStorage.setItem(LOOK, JSON.stringify(next));
    setLook(next);
  };
  return [look, change] as const;
}

const FOCUS = 'cotejo.leitura';
type Panels = { aside: boolean; panel: boolean };

/**
 * The two panels, and the reading mode, which closes both and then puts them back as they were. A panel may still open during it, for what
 * is only shown there: turning the mode on again closes it, and what is put back is the same. Opening or closing one by its button is
 * arranging them anew, and there is nothing left to put back.
 */
export function usePanelsOpen(asked: boolean) {
  const usual = { aside: innerWidth >= 1180, panel: true };
  const [before, setBefore] = useState<Panels | null>(() => (localStorage.getItem(FOCUS) ? usual : null));
  // An address that asks for a citation or a highlight is not of who is only reading.
  const [open, setOpen] = useState<Panels>(() => (before && !asked ? { aside: false, panel: false } : usual));
  const focus = !!before && !open.aside && !open.panel;
  const remember = (panels: Panels | null) => {
    setBefore(panels);
    if (panels) localStorage.setItem(FOCUS, '1'); else localStorage.removeItem(FOCUS);
  };
  return {
    ...open, focus,
    setAside: (aside: boolean) => setOpen((o) => ({ ...o, aside })),
    setPanel: (panel: boolean) => setOpen((o) => (o.panel === panel ? o : { ...o, panel })),
    toggle: (which: keyof Panels) => { remember(null); setOpen({ ...open, [which]: !open[which] }); },
    toggleFocus: () => {
      if (focus) { setOpen(before!); remember(null); } else { remember(before ?? open); setOpen({ aside: false, panel: false }); }
    },
  };
}

const WIDTH = 288;

/** The button `Aa` and what it opens. */
export function Appearance({ look, onLook, epub, focus, onFocus }: { look: Look; onLook: (patch: Partial<Look>) => void; epub: boolean; focus: boolean; onFocus: () => void }) {
  const [at, setAt] = useState<{ left: number; top: number } | null>(null);
  const root = useRef<HTMLSpanElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!at) return;
    const close = () => setAt(null);
    const away = (e: PointerEvent) => { if (!root.current!.contains(e.target as Node)) close(); };
    // Before the shortcuts of the Reader, where Esc leaves what is selected.
    const escape = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.stopImmediatePropagation(); close(); button.current!.focus(); } };
    addEventListener('pointerdown', away, true);
    addEventListener('keydown', escape, true);
    addEventListener('resize', close);
    return () => { removeEventListener('pointerdown', away, true); removeEventListener('keydown', escape, true); removeEventListener('resize', close); };
  }, [at]);
  const toggle = () => {
    const { left, bottom } = button.current!.getBoundingClientRect();
    setAt(at ? null : { left: Math.max(8, Math.min(left, innerWidth - WIDTH - 8)), top: bottom + 6 });
  };
  const row = <K extends keyof Look>(name: K, label: string) => (
    <div role="group" aria-label={label}>
      <p className="label">{label}</p>
      <div className="flex gap-1.5">
        {(Object.keys(CHOICES[name]) as Look[K][]).map((k) => {
          const theme = name === 'theme' ? THEMES[k as Look['theme']] : null;
          return (
            <button key={k} className={`btn flex-1 px-1 ${theme && look[name] === k ? 'outline-2 outline-accent' : ''}`} aria-pressed={look[name] === k} onClick={() => onLook({ [name]: k } as Partial<Look>)}
              style={theme ? { background: theme.paper, color: theme.ink } : name === 'font' ? { fontFamily: FONTS[k as Look['font']].family } : undefined}>{CHOICES[name][k].label}</button>
          );
        })}
      </div>
    </div>
  );
  return (
    <span ref={root}>
      <button ref={button} className="btn" aria-haspopup="dialog" aria-expanded={!!at} aria-label={tr`Aparência`} title={tr`Aparência: tema da página, letras e modo leitura`} onClick={toggle}>Aa</button>
      {at && (
        <div role="dialog" aria-label={tr`Aparência`} className="card fixed z-30 shadow-lg p-3 space-y-3" style={{ ...at, width: WIDTH }}>
          {row('theme', tr`Tema`)}
          {epub && <>{row('font', tr`Fonte`)}{row('leading', tr`Entrelinha`)}{row('width', tr`Largura da coluna`)}</>}
          <label className="flex gap-2 text-xs border-t border-line pt-3">
            <input type="checkbox" role="switch" checked={focus} onChange={onFocus} />
            <span>{tr`Modo leitura`}<span className="block text-muted">{tr`Recolhe o Sumário e o Painel; ao desligar, voltam como estavam.`}</span></span>
          </label>
        </div>
      )}
    </span>
  );
}
