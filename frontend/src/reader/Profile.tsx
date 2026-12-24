import { LOCALE, tr } from '../lang';
import { LANGUAGES, Profile, SYSTEMS } from '../types';

const count = (n: number) => n.toLocaleString(LOCALE);

/** `Cita por notas de rodapé (391), autor e data no texto (20)`. */
export function howItCites({ systems }: Profile) {
  const used = Object.entries(systems).map(([k, n]) => `${SYSTEMS[k].toLowerCase()} (${count(n)})`);
  return used.length ? tr`Cita por ${used.join(', ')}` : tr`Não reconheci como esta obra cita`;
}

/** What the program recognised in a document, for the user to correct before it is read again. */
export function ProfileFields({ profile, said, onChange }: { profile: Profile; said: Record<string, boolean>; onChange: (said: Record<string, boolean>) => void }) {
  const systems = Object.entries({ ...profile.systems, ...profile.unused });
  const found = [
    LANGUAGES[profile.language] && tr`Obra em ${LANGUAGES[profile.language]}.`,
    profile.bibliography ? tr`Bibliografia com ${count(profile.bibliography)} referências.` : tr`Não encontrei a bibliografia.`,
    profile.siglas > 0 && tr`${count(profile.siglas)} siglas explicadas.`,
  ];
  return (
    <fieldset className="mt-4">
      <legend className="text-muted mb-2">{found.filter(Boolean).join(' ')}{systems.length > 0 && tr` Desmarque o que não for citação:`}</legend>
      {Object.keys(SYSTEMS).flatMap((key) => systems.filter(([k]) => k === key)).map(([key, n]) => (
        <label key={key} className="flex gap-2 py-0.5">
          <input type="checkbox" checked={said[key] ?? key in profile.systems} onChange={(e) => onChange({ ...said, [key]: e.target.checked })} />
          {SYSTEMS[key]} <span className="text-muted tabular-nums">{count(n)}</span>
        </label>
      ))}
    </fieldset>
  );
}
