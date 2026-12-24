import { tr } from '../lang';
import { Area } from '../route';
import { Dialog } from '../ui';

/** Keys pressed together are joined by ` + `, those that do the same, or the opposite, by ` | `, and the ends of a row of them by ` a `. */
type Shortcut = [keys: string, does: string];

/** Every shortcut of the program, by where it works: without `areas`, in all. A new one, or one that changes, must be written here too. */
const SHORTCUTS: { title: string; areas?: Area[]; items: Shortcut[] }[] = [
  {
    title: tr`Em todo o programa`,
    items: [
      ['?', tr`Abre esta janela`],
      ['Ctrl + K', tr`Busca na Biblioteca. Na janela separada dos códigos, procura um código`],
      ['Esc', tr`Fecha a janela aberta`],
    ],
  },
  {
    title: tr`Biblioteca`,
    areas: ['biblioteca'],
    items: [
      ['↓ | ↑', tr`Na busca, vão do campo aos resultados e de um a outro`],
      [tr`Clique`, tr`Mostra os detalhes da obra`],
      [tr`Dois cliques`, tr`Abrem a obra no Leitor`],
      [tr`Ctrl + clique`, tr`Marca ou desmarca a obra, para agir em várias de uma vez`],
      [tr`Shift + clique`, tr`Marca todas, da última clicada até esta`],
      [tr`Botão do meio`, tr`Abre a obra em outra aba`],
    ],
  },
  {
    title: tr`Leitor: ler e navegar`,
    areas: ['leitor'],
    items: [
      ['Ctrl + F', tr`Busca no texto da obra`],
      ['Enter | Shift + Enter', tr`Na busca, resultado seguinte ou anterior`],
      ['F3 | Shift + F3', tr`Trecho seguinte ou anterior dos que a busca da Biblioteca achou`],
      ['J | K', tr`Citação ou destaque seguinte ou anterior`],
      ['Esc', tr`Solta o que está selecionado e volta à lista`],
      ['Ctrl + Z', tr`Desfaz a última mudança em citações ou destaques`],
      ['Ctrl + + | Ctrl + -', tr`Aumenta ou diminui a página`],
      [tr`Ctrl + roda do mouse`, tr`O mesmo, no ponto em que está o mouse`],
      ['Ctrl + 0', tr`Volta a 100%`],
      [tr`Dois cliques`, tr`Na linha entre dois painéis, voltam ao tamanho padrão`],
    ],
  },
  {
    title: tr`Leitor: com um trecho do texto selecionado`,
    areas: ['leitor'],
    items: [
      ['H | U', tr`Destaca ou sublinha, com a última cor usada`],
      [tr`1 a 8`, tr`Destaca com uma das oito cores, na ordem em que aparecem`],
      ['E', tr`Destaca e escolhe um código`],
      ['R', tr`Destaca e aplica o último código usado`],
      ['Ctrl + C', tr`Copia o texto`],
      ['T', tr`Traduz, com o tradutor escolhido nas configurações, ou fecha a tradução`],
    ],
  },
  {
    title: tr`Leitor: com um destaque aberto`,
    areas: ['leitor'],
    items: [
      ['E', tr`Aplica ou tira um código. Na lista, vale para todos os marcados`],
      ['R', tr`Aplica o último código usado`],
      [tr`1 a 8`, tr`Muda a cor`],
      ['H | U', tr`Muda para destaque ou para sublinhado`],
      ['C', tr`Escreve o comentário`],
      ['Ctrl + Enter | Esc', tr`Termina o comentário`],
      ['X', tr`Exclui o destaque`],
      [tr`Shift + clique`, tr`Nas caixas da lista, marca todos até ali`],
    ],
  },
  {
    title: tr`Leitor: conferir as citações`,
    areas: ['leitor'],
    items: [
      ['C', tr`Confirma a citação`],
      ['E', tr`Corrige a citação. Numa nota sem citação, cria uma`],
      ['X', tr`Não é citação. Numa nota sem citação, diz que é só comentário`],
      ['A', tr`Aceita a sugestão da IA`],
      ['A | X', tr`Na citação que só a IA viu, cria ou descarta`],
    ],
  },
  {
    title: tr`Códigos`,
    areas: ['codigos'],
    items: [
      [tr`Ctrl + clique`, tr`Soma o código à seleção, ou o tira dela`],
      [tr`Arrastar`, tr`Leva o código, ou todos os marcados se ele é um deles, para dentro de outro ou para o primeiro nível. Em Juntar, que aparece no outro código, viram um só. Sobre um destaque, também no Leitor de outra janela, são aplicados a ele`],
      [tr`Shift + clique`, tr`Na janela separada, no botão +: na codificação em sequência, aplica sem passar ao destaque seguinte`],
      ['Ctrl + Z', tr`Na janela separada, desfaz o último código aplicado dali`],
    ],
  },
  {
    title: tr`Aplicar códigos no Leitor`,
    areas: ['leitor', 'codigos'],
    items: [
      ['Ctrl + Shift + E', tr`Escolhe um código, mesmo enquanto você escreve um comentário`],
      ['Ctrl + Shift + D', tr`Aplica o último código usado`],
      [tr`Ctrl + Shift + 1 a 9`, tr`Aplica um dos códigos fixados`],
      ['↑ | ↓', tr`Na lista de códigos, anda entre eles`],
      ['Enter', tr`Aplica o código escolhido, ou o tira se já estava aplicado`],
      ['Shift + Enter', tr`Aplica e continua na lista, para aplicar outro`],
    ],
  },
  {
    title: tr`Mapas e Dissertação`,
    areas: ['mapas', 'dissertacao'],
    items: [
      ['Esc', tr`Solta o que está escolhido e fecha o painel dos trechos`],
      ['Tab | Enter', tr`Anda pelos itens do desenho e escolhe um`],
      ['Enter', tr`Na busca da Rede do acervo, escolhe a primeira obra encontrada`],
      [tr`Roda do mouse`, tr`Em Quem cita quem, aproxima ou afasta. Arrastar move o desenho`],
    ],
  },
];

const Keys = ({ keys }: { keys: string }) => (
  <>
    {keys.split(/( \| )/).map((one, i) => (i % 2 ? <span key={i} className="text-muted"> / </span> : (
      <span key={i} className="whitespace-nowrap">
        {one.split(/( \+ | a | to )/).map((k, j) => (j % 2 ? <span key={j} className="text-muted">{k}</span> : <kbd key={j}>{k}</kbd>))}
      </span>
    )))}
  </>
);

/** The shortcuts of the program; those of the screen that is open come first. */
export function HelpDialog({ area, onClose }: { area: Area; onClose: () => void }) {
  const here = SHORTCUTS.filter((g) => g.areas?.includes(area)).concat(SHORTCUTS.filter((g) => !g.areas));
  const others = SHORTCUTS.filter((g) => !here.includes(g));
  const list = (groups: typeof SHORTCUTS) => (
    <div className="md:columns-2 gap-8">
      {groups.map((g) => (
        <section key={g.title} className="break-inside-avoid pb-5">
          <h4 className="font-semibold mb-1">{g.title}</h4>
          <dl>
            {g.items.map(([keys, does]) => (
              <div key={keys + does} className="grid grid-cols-[9.5rem_minmax(0,1fr)] gap-3 py-1.5 border-t border-line text-xs">
                <dt className="leading-6"><Keys keys={keys} /></dt>
                <dd className="self-center">{does}</dd>
              </div>
            ))}
          </dl>
        </section>
      ))}
    </div>
  );
  return (
    <Dialog title={tr`Atalhos do programa`} onClose={onClose} wide>
      <h3 className="text-xs text-accent mb-2">{tr`Nesta tela`}</h3>
      {list(here)}
      <h3 className="text-xs text-accent mb-2">{tr`No resto do programa`}</h3>
      {list(others)}
      <p className="text-xs text-muted">{tr`As teclas de uma letra só não valem enquanto você escreve em um campo.`}</p>
    </Dialog>
  );
}
