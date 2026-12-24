import { useEffect, useMemo, useRef, useState } from 'react';
import * as d3 from 'd3';
import { tr } from '../lang';
import { DEPTHS, STANCES, UniverseNode, yearLabel } from '../types';
import { saveSvg } from '../ui';

interface Props {
  author: string;
  texts: number;
  total: number;
  nodes: UniverseNode[];
  selectedKey?: string | null;
  onSelect: (node: UniverseNode) => void;
}

const W = 1080;
const H = 720;
const CX = W / 2 + 10;
const CY = H / 2 + 6;
const INNER_R = 64;
const OUTER_R = 296;
/** The table beside the chart lists them all; more circles than this overlap. */
const MAX_CIRCLES = 45;
const LEGENDS = {
  depth: ['central', 'substantive', 'supporting', 'passing'].map((k) => [DEPTHS[k].label, DEPTHS[k].color]),
  stance: ['builds_on', 'criticizes', 'evidence', 'cites'].map((k) => [k === 'cites' ? tr`Cita ou compara` : STANCES[k].label, STANCES[k].color]),
};

const subLabel = (n: UniverseNode) => (n.texts_count > 1 ? tr`${n.events}× em ${n.texts_count} obras` : `${n.events}×`);

/** Whom an author cites: area = citations, distance to the centre = in how many works, clockwise = when first cited. */
export function PolarUniverseChart({ author, texts, total, nodes: all, selectedKey, onSelect }: Props) {
  const nodes = useMemo(() => all.slice(0, MAX_CIRCLES), [all]);
  const svgRef = useRef<SVGSVGElement>(null);
  const [colorBy, setColorBy] = useState<'depth' | 'stance'>('depth');
  const [names, setNames] = useState(25);
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [hovered, setHovered] = useState<UniverseNode | null>(null);
  const drag = useRef<{ x: number; y: number; px: number; py: number } | null>(null);
  const surname = author.split(' ').slice(-1)[0];

  const zoomBy = (d: number) => setZoom((z) => Math.min(2.5, Math.max(0.6, z + d)));
  useEffect(() => {
    // React listens to the wheel passively, which would let the page scroll along.
    const svg = svgRef.current!;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      zoomBy(e.deltaY < 0 ? 0.1 : -0.1);
    };
    svg.addEventListener('wheel', onWheel, { passive: false });
    return () => svg.removeEventListener('wheel', onWheel);
  }, []);

  const layout = useMemo(() => {
    if (!nodes.length) return { placed: [], rings: [], yearTicks: [] };
    const maxTexts = Math.max(2, ...nodes.map((n) => n.texts_count));
    const maxEvents = Math.max(2, ...nodes.map((n) => n.events));

    const rRadius = (events: number) => 6.5 + Math.sqrt(events / maxEvents) * 20;
    // Nearer center = cited in MORE of the texts 
    const distForTexts = (t: number) => {
      const ratio = Math.log(t + 0.5) / Math.log(maxTexts + 0.5);
      return OUTER_R - ratio * (OUTER_R - (INNER_R + 28));
    };

    // Group nodes by first_year and allocate angular wedges proportional to density
    // so that dense years fan out clockwise
    const sortedByYear = [...nodes].sort((a, b) => a.first_year - b.first_year || b.events - a.events);
    const totalCount = sortedByYear.length;
    const angleMap = new Map<string, number>();
    const yearFirstAngle = new Map<number, number>();
    const yearLastAngle = new Map<number, number>();

    sortedByYear.forEach((n, idx) => {
      const ang = -Math.PI / 2 + 0.14 + (idx / Math.max(1, totalCount)) * (Math.PI * 1.92);
      angleMap.set(n.key, ang);
      if (!yearFirstAngle.has(n.first_year)) yearFirstAngle.set(n.first_year, ang);
      yearLastAngle.set(n.first_year, ang);
    });

    const simNodes = nodes.map((n) => {
      const dist = distForTexts(n.texts_count);
      const ang = angleMap.get(n.key) ?? -Math.PI / 2;
      return {
        ...n,
        r: rRadius(n.events),
        ang,
        targetX: CX + Math.cos(ang) * dist,
        targetY: CY + Math.sin(ang) * dist,
        x: CX + Math.cos(ang) * dist,
        y: CY + Math.sin(ang) * dist,
      };
    });

    const sim = d3
      .forceSimulation(simNodes as any)
      .force('x', d3.forceX((d: any) => d.targetX).strength(0.5))
      .force('y', d3.forceY((d: any) => d.targetY).strength(0.5))
      .force('collide', d3.forceCollide((d: any) => d.r + 10).iterations(8))
      .stop();

    for (let i = 0; i < 200; i++) {
      sim.tick();
      for (const d of simNodes as any[]) {
        const dx = d.x - CX;
        const dy = d.y - CY;
        const dist = Math.hypot(dx, dy) || 1;
        const minDist = INNER_R + d.r + 12;
        const maxDist = OUTER_R - 4;
        if (dist < minDist) {
          d.x = CX + (dx / dist) * minDist;
          d.y = CY + (dy / dist) * minDist;
        } else if (dist > maxDist) {
          d.x = CX + (dx / dist) * maxDist;
          d.y = CY + (dy / dist) * maxDist;
        }
      }
    }

    const distinctYears = Array.from(yearFirstAngle.keys()).filter(Boolean).sort((a, b) => a - b);
    const yearTicks = distinctYears.map((yr) => {
      const ang = ((yearFirstAngle.get(yr) || 0) + (yearLastAngle.get(yr) || 0)) / 2;
      return {
        year: yr,
        x1: CX + Math.cos(ang) * (OUTER_R + 10),
        y1: CY + Math.sin(ang) * (OUTER_R + 10),
        x2: CX + Math.cos(ang) * (OUTER_R + 18),
        y2: CY + Math.sin(ang) * (OUTER_R + 18),
        lx: CX + Math.cos(ang) * (OUTER_R + 34),
        ly: CY + Math.sin(ang) * (OUTER_R + 34),
      };
    });

    // True 2D bounding-box label solver: avoids ALL circles, ALL year ticks,
    // the title block, the legend block, and ALL previously placed labels!
    type Box = { x1: number; y1: number; x2: number; y2: number };
    const occupied: Box[] = [
      // Top-left title block
      { x1: 12, y1: 10, x2: 330, y2: 64 },
      // Bottom-left legend block
      { x1: 12, y1: H - 96, x2: 380, y2: H - 4 },
      // Center anchor circle
      { x1: CX - INNER_R - 6, y1: CY - INNER_R - 6, x2: CX + INNER_R + 6, y2: CY + INNER_R + 6 },
      // Year tick labels
      ...yearTicks.map((t) => ({ x1: t.lx - 22, y1: t.ly - 10, x2: t.lx + 22, y2: t.ly + 10 })),
    ];

    const boxesOverlap = (a: Box, b: Box) =>
      !(a.x2 < b.x1 || a.x1 > b.x2 || a.y2 < b.y1 || a.y1 > b.y2);

    const hitsAnyCircle = (b: Box, ignoreKey: string) => {
      for (const c of simNodes as any[]) {
        if (c.key === ignoreKey) continue;
        const pad = c.r + 5;
        const cx1 = c.x - pad;
        const cy1 = c.y - pad;
        const cx2 = c.x + pad;
        const cy2 = c.y + pad;
        if (!(b.x2 < cx1 || b.x1 > cx2 || b.y2 < cy1 || b.y1 > cy2)) return true;
      }
      return false;
    };

    const sortedForLabels = simNodes.map((n: any, idx: number) => ({ ...n, origIdx: idx }));
    const withLabels = sortedForLabels.map((n: any) => {
      const showSub = n.events >= 14 || n.origIdx < 5;
      const charW = n.origIdx < 6 ? 6.8 : 6.2;
      const subText = subLabel(n);
      const labelW = Math.max(n.name.length * charW, showSub ? subText.length * 5.0 : 0) + 10;
      const labelH = showSub ? 28 : 16;

      const radAng = Math.atan2(n.y - CY, n.x - CX);
      const defaultRight = Math.cos(radAng) >= 0;

      // Candidate offsets: try close radial first, then fan out tangentially & outward
      const candidates: { lx: number; ly: number; isRight: boolean }[] = [];
      for (const extraR of [n.r + 12, n.r + 28, n.r + 48, n.r + 74, n.r + 104, n.r + 136]) {
        for (const dAng of [0, 0.18, -0.18, 0.36, -0.36, 0.58, -0.58]) {
          const a = radAng + dAng;
          const cx = n.x + Math.cos(a) * extraR;
          const cy = n.y + Math.sin(a) * extraR;
          candidates.push({ lx: cx, ly: cy, isRight: Math.cos(a) >= 0 });
        }
      }

      let chosen = { lx: n.x + (defaultRight ? n.r + 12 : -(n.r + 12)), ly: n.y, isRight: defaultRight };
      let chosenBox: Box | null = null;

      for (const cand of candidates) {
        const x1 = cand.isRight ? cand.lx - 2 : cand.lx - labelW;
        const x2 = cand.isRight ? cand.lx + labelW : cand.lx + 2;
        const y1 = cand.ly - (showSub ? 12 : 8);
        const y2 = y1 + labelH;
        if (x1 < 14 || x2 > W - 14 || y1 < 16 || y2 > H - 16) continue;
        const box: Box = { x1, y1, x2, y2 };
        if (hitsAnyCircle(box, n.key)) continue;
        if (occupied.some((ob) => boxesOverlap(box, ob))) continue;
        chosen = cand;
        chosenBox = box;
        break;
      }

      if (chosenBox) {
        occupied.push(chosenBox);
      } else {
        occupied.push({
          x1: chosen.isRight ? chosen.lx : chosen.lx - labelW,
          y1: chosen.ly - 10,
          x2: chosen.isRight ? chosen.lx + labelW : chosen.lx,
          y2: chosen.ly + labelH - 10,
        });
      }

      // Compute clean leader line edge anchor on bubble perimeter
      const lAng = Math.atan2(chosen.ly - n.y, chosen.lx - n.x);
      return {
        ...n,
        showSub,
        lx: chosen.lx,
        ly: chosen.ly,
        isRight: chosen.isRight,
        edgeX: n.x + Math.cos(lAng) * (n.r + 1.5),
        edgeY: n.y + Math.sin(lAng) * (n.r + 1.5),
        leaderDist: Math.hypot(chosen.lx - n.x, chosen.ly - n.y) - n.r,
      };
    });

    const ringLevels = Array.from(new Set([1, 2, Math.min(5, maxTexts), maxTexts]))
      .filter((v) => v <= Math.max(...nodes.map((n) => n.texts_count)))
      .sort((a, b) => a - b);
    const rings = ringLevels.map((lvl) => ({
      label: lvl === 1 ? tr`1 obra` : tr`${lvl} obras`,
      r: distForTexts(lvl),
    }));

    return { placed: withLabels, rings, yearTicks };
  }, [nodes]);

  const fill = (n: UniverseNode) =>
    colorBy === 'stance' ? (STANCES[n.dominant_stance] ?? STANCES.cites).color : (DEPTHS[n.deepest_engagement] ?? DEPTHS.undetermined).color;

  return (
    <div className="card overflow-hidden">
      <div className="flex flex-wrap items-center gap-3 px-3 py-2 border-b border-line text-xs text-muted">
        <label>
          {tr`Cor `}
          <select className="input" value={colorBy} onChange={(e) => setColorBy(e.target.value as 'depth' | 'stance')}>
            <option value="depth">{tr`peso da citação`}</option>
            <option value="stance">{tr`atitude predominante`}</option>
          </select>
        </label>
        <label>
          {tr`Nomes `}
          <select className="input" value={names} onChange={(e) => setNames(Number(e.target.value))}>
            <option value={10}>10</option>
            <option value={25}>25</option>
            <option value={999}>{tr`todos`}</option>
          </select>
        </label>
        <span className="ml-auto flex gap-1">
          <button className="btn" aria-label={tr`Afastar`} onClick={() => zoomBy(-0.15)}>−</button>
          <button className="btn" aria-label={tr`Aproximar`} onClick={() => zoomBy(0.15)}>+</button>
          <button className="btn" onClick={() => { setZoom(1); setPan({ x: 0, y: 0 }); }}>{tr`Ajustar`}</button>
          <button className="btn" onClick={() => saveSvg(svgRef.current!, tr`quem-${author}-cita`)}>{tr`Salvar SVG`}</button>
        </span>
      </div>

      <div className="relative select-none cursor-grab active:cursor-grabbing"
        onMouseDown={(e) => (drag.current = { x: e.clientX, y: e.clientY, px: pan.x, py: pan.y })}
        onMouseMove={(e) => {
          const d = drag.current;
          if (d) setPan({ x: d.px + e.clientX - d.x, y: d.py + e.clientY - d.y });
        }}
        onMouseUp={() => (drag.current = null)}
        onMouseLeave={() => (drag.current = null)}
      >
        <svg ref={svgRef} viewBox={`0 0 ${W} ${H}`} className="w-full h-auto max-h-[72vh] block" fontFamily="Inter Variable, sans-serif">
          <rect width={W} height={H} fill="#11141a" />
          <g transform={`translate(${pan.x + CX}, ${pan.y + CY}) scale(${zoom}) translate(${-CX}, ${-CY})`}>
            {layout.rings.map((ring) => (
              <g key={ring.label}>
                <circle cx={CX} cy={CY} r={ring.r} fill="none" stroke="#242b38" />
                <text x={CX} y={CY - ring.r + 12} textAnchor="middle" fill="#7c8599" fontSize="9.5">{ring.label}</text>
              </g>
            ))}
            {layout.yearTicks.map((t) => (
              <g key={t.year}>
                <line x1={t.x1} y1={t.y1} x2={t.x2} y2={t.y2} stroke="#363f52" />
                <text x={t.lx} y={t.ly + 3} textAnchor="middle" fill="#7c8599" fontSize="10">{t.year}</text>
              </g>
            ))}
            <circle cx={CX} cy={CY} r={INNER_R} fill="#1a202c" stroke="#2d3546" />
            <text x={CX} y={CY - 2} textAnchor="middle" fill="#f1f4f9" fontSize="14.5" fontWeight="600">{surname}</text>
            <text x={CX} y={CY + 15} textAnchor="middle" fill="#8b94a6" fontSize="10.5">{texts} {texts === 1 ? tr`obra` : tr`obras`}</text>

            {layout.placed.map((n: any) => {
              const active = selectedKey === n.key || hovered?.key === n.key;
              const labelled = n.origIdx < names || active;
              const anchor = n.isRight ? 'start' : 'end';
              return (
                <g key={n.key} className="cursor-pointer" tabIndex={0} role="button" aria-label={tr`${n.name}, ${n.events} citações`}
                  onMouseEnter={() => setHovered(n)} onMouseLeave={() => setHovered(null)}
                  onFocus={() => setHovered(n)} onBlur={() => setHovered(null)}
                  onClick={() => onSelect(n)} onKeyDown={(e) => e.key === 'Enter' && onSelect(n)}
                >
                  {labelled && n.leaderDist > 14 && (
                    <line x1={n.edgeX} y1={n.edgeY} x2={n.lx + (n.isRight ? -3 : 3)} y2={n.ly} stroke={active ? '#7ab3ff' : '#434f68'} />
                  )}
                  <circle cx={n.x} cy={n.y} r={n.r} fill={fill(n)} stroke={active ? '#ffffff' : '#11141a'} strokeWidth={2} />
                  {labelled && (
                    <g pointerEvents="none" textAnchor={anchor} paintOrder="stroke" stroke="#11141a" strokeWidth={3} strokeLinejoin="round">
                      <text x={n.lx} y={n.ly + (n.showSub ? -1 : 3.5)} fill="#e2e7f0" fontSize={n.origIdx < 6 ? 11.5 : 10.2} fontWeight={n.origIdx < 6 ? 600 : 500}>{n.name}</text>
                      {n.showSub && <text x={n.lx} y={n.ly + 11} fill="#8a95ab" fontSize="9">{subLabel(n)}</text>}
                    </g>
                  )}
                </g>
              );
            })}
          </g>

          <text x={24} y={34} fill="#eef1f7" fontSize="19" fontWeight="600" fontFamily="Georgia, serif">{tr`Quem ${author} cita`}</text>
          <text x={24} y={53} fill="#8b94a6" fontSize="11.5">
            {nodes.length < total ? tr`os ${nodes.length} principais de ${total} autores e fontes` : tr`${total} autores e fontes`}
          </text>
          <g transform={`translate(24, ${H - 50})`}>
            {LEGENDS[colorBy].map(([label, color], i) => (
              <g key={label} transform={`translate(${i * 100}, 0)`}>
                <circle cx={5} cy={-3} r={5} fill={color} />
                <text x={15} fill="#9aa3b5" fontSize="10.5">{label}</text>
              </g>
            ))}
            <text y={20} fill="#7c8599" fontSize="10">{tr`área = número de citações · mais perto do centro = citado em mais obras`}</text>
            <text y={34} fill="#7c8599" fontSize="10">{tr`sentido horário = ano da obra em que aparece primeiro`}</text>
          </g>
        </svg>

        {hovered && (
          <div className="pointer-events-none absolute top-3 right-3 w-72 card p-3 text-xs shadow-2xl">
            <div className="font-semibold text-[13px]">{hovered.name}</div>
            <div className="text-muted mt-0.5">
              {tr`${hovered.events} citações de ${hovered.works_cited} ${hovered.works_cited === 1 ? tr`título` : tr`títulos`} · desde ${yearLabel(hovered.first_year)}`}
            </div>
            <div className="mt-1.5">{tr`Mais citado: ${hovered.top_work_title}`}</div>
            <div className="mt-1.5 text-muted">
              {Object.entries(hovered.stances).map(([k, n]) => `${STANCES[k]?.label ?? k} ${n}`).join(' · ')}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
