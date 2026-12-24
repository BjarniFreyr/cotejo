import { useMemo, useRef, useState } from 'react';
import * as d3 from 'd3';
import { tr } from '../lang';
import { DEPTHS, SharedPerson, SharedUniverse, UniverseNode } from '../types';
import { saveSvg } from '../ui';

interface Props {
  data: SharedUniverse;
  onSelect: (side: 'a' | 'b', person: { thinker_id: number | null; name: string }) => void;
}

const W = 820;
const H = 580;
const PAD_X = 122;
const CY = H / 2 - 14;
/** Surname of a person; a newspaper or archive keeps its short name whole. */
const shortName = (name: string) => (name.length <= 16 ? name : name.replace(/,? (Jr|Sr)\.?$/, '').split(' ').slice(-1)[0]);
const color = (depth: string) => (DEPTHS[depth] ?? DEPTHS.undetermined).color;

function OnlyList({ name, nodes, onPick }: { name: string; nodes: UniverseNode[]; onPick: (n: UniverseNode) => void }) {
  return (
    <div className="p-3 max-h-[560px] overflow-y-auto">
      <h3 className="font-semibold text-xs mb-2">{tr`Só ${name} cita`}</h3>
      {!nodes.length && <p className="text-muted text-xs">{tr`Ninguém.`}</p>}
      {nodes.map((n) => (
        <button key={n.key} onClick={() => onPick(n)} className="row w-full flex items-center gap-2 px-1.5 py-1 text-xs text-left">
          <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ background: color(n.deepest_engagement) }} />
          <span className="truncate flex-1">{n.name}</span>
          <span className="text-muted tabular-nums">{n.events}</span>
        </button>
      ))}
    </div>
  );
}

/** Whom two authors both cite. Each circle is split: left half is A's use of that person, right half is B's. */
export function SharedUniverseChart({ data, onSelect }: Props) {
  const svgRef = useRef<SVGSVGElement>(null);
  const [hovered, setHovered] = useState<SharedPerson | null>(null);
  const cross = data.cross_citations;
  // Any more and circles push each other sideways, where position would lie about who cites more.
  const sharedPersons = useMemo(() => data.shared_persons.slice(0, 24), [data]);
  const a = data.thinker_a.name.split(' ').slice(-1)[0];
  const b = data.thinker_b.name.split(' ').slice(-1)[0];

  const placed = useMemo(() => {
    if (!sharedPersons.length) return [];
    const maxMin = Math.max(2, ...sharedPersons.map((p) => p.min_events));
    const xScale = d3.scaleLinear().domain([-2.1, 2.1]).range([PAD_X + 36, W - PAD_X - 36]).clamp(true);
    const rScale = (m: number) => 9 + Math.sqrt(m / maxMin) * 25;

    const simNodes = sharedPersons.map((p, idx) => ({
      ...p,
      r: rScale(p.min_events),
      targetX: xScale(p.log_ratio),
      targetY: CY + ((idx % 5) - 2) * 38,
      x: xScale(p.log_ratio),
      y: CY + ((idx % 5) - 2) * 38,
    }));

    const sim = d3
      .forceSimulation(simNodes as any)
      .force('x', d3.forceX((d: any) => d.targetX).strength(1))
      .force('y', d3.forceY(CY).strength(0.02))
      .force('collide', d3.forceCollide((d: any) => d.r + 18).iterations(8))
      .stop();

    for (let i = 0; i < 180; i++) {
      sim.tick();
      for (const d of simNodes as any[]) {
        d.y = Math.max(54 + d.r, Math.min(H - 86 - d.r, d.y));
        d.x = Math.max(PAD_X + 24 + d.r, Math.min(W - PAD_X - 24 - d.r, d.x));
      }
    }

    // 2D collision-free label placement for shared bubbles
    type Box = { x1: number; y1: number; x2: number; y2: number };
    const occupied: Box[] = [
      // Top midline label
      { x1: W / 2 - 75, y1: 4, x2: W / 2 + 75, y2: 28 },
      // Left & right thinker anchor circles + captions
      { x1: 4, y1: CY - 55, x2: 112, y2: CY + 92 },
      { x1: W - 112, y1: CY - 55, x2: W - 4, y2: CY + 92 },
      // Bottom axis
      { x1: 80, y1: H - 56, x2: W - 80, y2: H },
    ];

    const boxesOverlap = (a: Box, b: Box) =>
      !(a.x2 < b.x1 || a.x1 > b.x2 || a.y2 < b.y1 || a.y1 > b.y2);

    const hitsOtherCircle = (b: Box, ignoreKey: string) => {
      for (const c of simNodes as any[]) {
        if (c.key === ignoreKey) continue;
        const pad = c.r + 4;
        if (!(b.x2 < c.x - pad || b.x1 > c.x + pad || b.y2 < c.y - pad || b.y1 > c.y + pad)) return true;
      }
      return false;
    };

    return (simNodes as any[]).map((p) => {
      const surname = shortName(p.name);
      const textW = Math.max(surname.length * 6.5, `${p.a_events} | ${p.b_events}`.length * 5.2) + 8;
      // Only put text inside circle if bubble is large enough and the text fits
      const fitsInside = p.r >= 26 && textW <= p.r * 1.85;
      if (fitsInside) {
        return { ...p, surname, fitsInside: true, lx: p.x, ly: p.y, anchor: 'middle' as const, showLeader: false };
      }

      const labelH = 24;
      const sideRight = p.x >= W / 2;
      const candidates: { lx: number; ly: number; anchor: 'start' | 'end' | 'middle' }[] = [
        { lx: p.x, ly: p.y - p.r - 14, anchor: 'middle' },
        { lx: p.x, ly: p.y + p.r + 16, anchor: 'middle' },
        { lx: p.x + (sideRight ? p.r + 12 : -(p.r + 12)), ly: p.y, anchor: sideRight ? 'start' : 'end' },
        { lx: p.x + (!sideRight ? p.r + 12 : -(p.r + 12)), ly: p.y, anchor: !sideRight ? 'start' : 'end' },
      ];
      for (const dist of [p.r + 30, p.r + 52, p.r + 78, p.r + 106]) {
        for (const deg of [-70, -45, -20, 20, 45, 70, 110, 145, -145, -110]) {
          const rad = (deg * Math.PI) / 180;
          const cx = p.x + Math.cos(rad) * dist;
          const cy = p.y + Math.sin(rad) * dist;
          candidates.push({ lx: cx, ly: cy, anchor: Math.cos(rad) >= 0 ? 'start' : 'end' });
        }
      }

      let chosen = candidates[0];
      let chosenBox: Box | null = null;
      for (const cand of candidates) {
        const x1 = cand.anchor === 'middle' ? cand.lx - textW / 2 : cand.anchor === 'start' ? cand.lx - 2 : cand.lx - textW;
        const x2 = cand.anchor === 'middle' ? cand.lx + textW / 2 : cand.anchor === 'start' ? cand.lx + textW : cand.lx + 2;
        const y1 = cand.ly - 11;
        const y2 = y1 + labelH;
        if (x1 < 114 || x2 > W - 114 || y1 < 24 || y2 > H - 56) continue;
        const box: Box = { x1, y1, x2, y2 };
        if (hitsOtherCircle(box, p.key)) continue;
        if (occupied.some((ob) => boxesOverlap(box, ob))) continue;
        chosen = cand;
        chosenBox = box;
        break;
      }

      if (chosenBox) {
        occupied.push(chosenBox);
      }
      const lAng = Math.atan2(chosen.ly - p.y, chosen.lx - p.x);
      const edgeX = p.x + Math.cos(lAng) * (p.r + 1.5);
      const edgeY = p.y + Math.sin(lAng) * (p.r + 1.5);
      const showLeader = Math.hypot(chosen.lx - p.x, chosen.ly - p.y) - p.r > 18;
      return { ...p, surname, fitsInside: false, lx: chosen.lx, ly: chosen.ly, anchor: chosen.anchor, edgeX, edgeY, showLeader };
    });
  }, [sharedPersons]);

  const anchors = [
    { x: 56, name: a, other: b, texts: data.summary_a.texts_held, cites: cross.a_cites_b_events },
    { x: W - 56, name: b, other: a, texts: data.summary_b.texts_held, cites: cross.b_cites_a_events },
  ];

  return (
    <div className="card overflow-hidden">
      <div className="flex flex-wrap items-center gap-3 px-3 py-2 border-b border-line text-xs text-muted">
        <span>
          {tr`${data.jaccard.shared_persons_total} em comum${data.jaccard.shared_persons_total > sharedPersons.length && tr`, os ${sharedPersons.length} principais no desenho`} (${data.jaccard.persons_pct}% de todos os citados). Metade esquerda = ${a}; direita = ${b}. Mais claro = citação de maior peso.`}
        </span>
        <button className="btn ml-auto" onClick={() => saveSvg(svgRef.current!, tr`${a}-e-${b}`)}>{tr`Salvar SVG`}</button>
      </div>
      <div className="grid lg:grid-cols-[190px_1fr_190px]">
        <OnlyList name={a} nodes={data.only_a} onPick={(n) => onSelect('a', n)} />
        <div className="relative">
          <svg ref={svgRef} viewBox={`0 0 ${W} ${H}`} className="w-full h-auto max-h-[68vh] block" fontFamily="Inter Variable, sans-serif">
            <rect width={W} height={H} fill="#11141a" />
            <line x1={W / 2} y1={28} x2={W / 2} y2={H - 52} stroke="#2a3242" />
            <text x={W / 2} y={18} textAnchor="middle" fill="#8b94a6" fontSize="10">{tr`citado igualmente pelos dois`}</text>
            {anchors.map((t) => (
              <g key={t.x} textAnchor="middle">
                <circle cx={t.x} cy={CY} r={44} fill="#1a202c" stroke="#2c3547" />
                <text x={t.x} y={CY - 4} fill="#eef1f7" fontSize="13" fontWeight="600">{t.name}</text>
                <text x={t.x} y={CY + 12} fill="#8b94a6" fontSize="10">{t.texts} {t.texts === 1 ? tr`obra` : tr`obras`}</text>
                <text x={t.x} y={CY + 62} fill="#8b94a6" fontSize="9.5">{tr`cita ${t.other} ${t.cites}×`}</text>
              </g>
            ))}
            {!sharedPersons.length && <text x={W / 2} y={CY} textAnchor="middle" fill="#8b94a6" fontSize="13">{tr`Nenhum autor citado pelos dois.`}</text>}

            {placed.map((p: any) => {
              const active = hovered?.key === p.key;
              const { r } = p;
              return (
                <g key={p.key} className="cursor-pointer" tabIndex={0} role="button" aria-label={`${p.name}: ${a} ${p.a_events}, ${b} ${p.b_events}`}
                  onMouseEnter={() => setHovered(p)} onMouseLeave={() => setHovered(null)}
                  onFocus={() => setHovered(p)} onBlur={() => setHovered(null)}
                  onClick={() => onSelect(p.a_events >= p.b_events ? 'a' : 'b', p)}
                  onKeyDown={(e) => e.key === 'Enter' && onSelect(p.a_events >= p.b_events ? 'a' : 'b', p)}
                >
                  {p.showLeader && (
                    <line x1={p.edgeX} y1={p.edgeY} x2={p.lx + (p.anchor === 'start' ? -3 : p.anchor === 'end' ? 3 : 0)} y2={p.ly} stroke="#434f68" />
                  )}
                  <g transform={`translate(${p.x}, ${p.y})`}>
                    <path d={`M 0 ${-r} A ${r} ${r} 0 0 0 0 ${r} Z`} fill={color(p.a_depth)} />
                    <path d={`M 0 ${-r} A ${r} ${r} 0 0 1 0 ${r} Z`} fill={color(p.b_depth)} />
                    <line y1={-r} y2={r} stroke="#11141a" strokeWidth={2} />
                    <circle r={r} fill="none" stroke={active ? '#ffffff' : '#11141a'} strokeWidth={2} />
                  </g>
                  <g pointerEvents="none" textAnchor={p.anchor} paintOrder="stroke" stroke="#11141a" strokeWidth={3} strokeLinejoin="round">
                    <text x={p.lx} y={p.ly - 1} fill="#ffffff" fontSize="10.5" fontWeight="600">{p.surname}</text>
                    <text x={p.lx} y={p.ly + 11} fill="#c3cde0" fontSize="9">{p.a_events} | {p.b_events}</text>
                  </g>
                </g>
              );
            })}

            <g transform={`translate(0, ${H - 42})`} fill="#8b94a6" fontSize="9.5" textAnchor="middle">
              <line x1={120} x2={W - 120} stroke="#363f52" />
              <text x={160} y={16}>10×</text>
              <text x={265} y={16}>3×</text>
              <text x={W / 2} y={16}>{tr`igual`}</text>
              <text x={W - 265} y={16}>3×</text>
              <text x={W - 160} y={16}>10×</text>
              <text x={210} y={32}>{tr`${a} cita mais`}</text>
              <text x={W - 210} y={32}>{tr`${b} cita mais`}</text>
            </g>
          </svg>
          {hovered && (
            <div className="pointer-events-none absolute top-3 right-3 w-60 card p-3 text-xs shadow-2xl">
              <div className="font-semibold text-[13px]">{hovered.name}</div>
              <div className="mt-1">{a}: {hovered.a_events}× · {DEPTHS[hovered.a_depth]?.label}</div>
              <div>{b}: {hovered.b_events}× · {DEPTHS[hovered.b_depth]?.label}</div>
            </div>
          )}
        </div>
        <OnlyList name={b} nodes={data.only_b} onPick={(n) => onSelect('b', n)} />
      </div>
    </div>
  );
}
