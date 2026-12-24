import { Area } from '../route';
import { Dialog } from '../ui';

/** Keys pressed together are joined by ` + `, those that do the same, or the opposite, by ` | `, and the ends of a row of them by ` a `. */
type Shortcut = [keys: string, does: string];

/** Every shortcut of the program, by where it works: without `areas`, in all. A new one, or one that changes, must be written here too. */
const SHORTCUTS: { title: string; areas?: Area[]; items: Shortcut[] }[] = [
  {
    title: 'Em todo o programa',
    items: [
      ['?', 'Abre esta janela'],
      ['Ctrl + K', 'Busca na Biblioteca. Na janela separada dos códigos, procura um código'],
      ['Esc', 'Fecha a janela aberta'],
    ],
  },
  {
    title: 'Biblioteca',
    areas: ['biblioteca'],
    items: [
      ['Clique', 'Mostra os detalhes da obra'],
      ['Dois cliques', 'Abrem a obra no Leitor'],
      ['Ctrl + clique', 'Marca ou desmarca a obra, para agir em várias de uma vez'],
      ['Shift + clique', 'Marca todas, da última clicada até esta'],
      ['Botão do meio', 'Abre a obra em outra aba'],
    ],
  },
  {
    title: 'Leitor: ler e navegar',
    areas: ['leitor'],
    items: [
      ['Ctrl + F', 'Busca no texto da obra'],
      ['Enter | Shift + Enter', 'Na busca, resultado seguinte ou anterior'],
      ['J | K', 'Citação ou destaque seguinte ou anterior'],
      ['Esc', 'Solta o que está selecionado e volta à lista'],
      ['Ctrl + Z', 'Desfaz a última mudança em citações ou destaques'],
      ['Ctrl + + | Ctrl + -', 'Aumenta ou diminui a página'],
      ['Ctrl + roda do mouse', 'O mesmo, no ponto em que está o mouse'],
      ['Ctrl + 0', 'Volta a 100%'],
      ['Dois cliques', 'Na linha entre dois painéis, voltam ao tamanho padrão'],
    ],
  },
  {
    title: 'Leitor: com um trecho do texto selecionado',
    areas: ['leitor'],
    items: [
      ['H | U', 'Destaca ou sublinha, com a última cor usada'],
      ['1 a 8', 'Destaca com uma das oito cores, na ordem em que aparecem'],
      ['E', 'Destaca e escolhe um código'],
      ['R', 'Destaca e aplica o último código usado'],
      ['Ctrl + C', 'Copia o texto'],
    ],
  },
  {
    title: 'Leitor: com um destaque aberto',
    areas: ['leitor'],
    items: [
      ['E', 'Aplica ou tira um código. Na lista, vale para todos os marcados'],
      ['R', 'Aplica o último código usado'],
      ['1 a 8', 'Muda a cor'],
      ['H | U', 'Muda para destaque ou para sublinhado'],
      ['C', 'Escreve o comentário'],
      ['Ctrl + Enter | Esc', 'Termina o comentário'],
      ['X', 'Exclui o destaque'],
      ['Shift + clique', 'Nas caixas da lista, marca todos até ali'],
    ],
  },
  {
    title: 'Leitor: conferir as citações',
    areas: ['leitor'],
    items: [
      ['C', 'Confirma a citação'],
      ['E', 'Corrige a citação. Numa nota sem citação, cria uma'],
      ['X', 'Não é citação. Numa nota sem citação, diz que é só comentário'],
      ['A', 'Aceita a sugestão da IA'],
      ['A | X', 'Na citação que só a IA viu, cria ou descarta'],
    ],
  },
  {
    title: 'Códigos',
    areas: ['codigos'],
    items: [
      ['Ctrl + clique', 'Soma o código à seleção, ou o tira dela'],
      ['Shift + clique', 'Na janela separada, no botão +: na codificação em sequência, aplica sem passar ao destaque seguinte'],
      ['Ctrl + Z', 'Na janela separada, desfaz o último código aplicado dali'],
    ],
  },
  {
    title: 'Aplicar códigos no Leitor',
    areas: ['leitor', 'codigos'],
    items: [
      ['Ctrl + Shift + E', 'Escolhe um código, mesmo enquanto você escreve um comentário'],
      ['Ctrl + Shift + D', 'Aplica o último código usado'],
      ['Ctrl + Shift + 1 a 9', 'Aplica um dos códigos fixados'],
      ['↑ | ↓', 'Na lista de códigos, anda entre eles'],
      ['Enter', 'Aplica o código escolhido, ou o tira se já estava aplicado'],
      ['Shift + Enter', 'Aplica e continua na lista, para aplicar outro'],
    ],
  },
  {
    title: 'Mapas e Dissertação',
    areas: ['mapas', 'dissertacao'],
    items: [
      ['Esc', 'Solta o que está escolhido e fecha o painel dos trechos'],
      ['Tab | Enter', 'Anda pelos itens do desenho e escolhe um'],
      ['Enter', 'Na busca da Rede do acervo, escolhe a primeira obra encontrada'],
      ['Roda do mouse', 'Em Quem cita quem, aproxima ou afasta. Arrastar move o desenho'],
    ],
  },
];

const Keys = ({ keys }: { keys: string }) => (
  <>
    {keys.split(/( \| )/).map((one, i) => (i % 2 ? <span key={i} className="text-muted"> / </span> : (
      <span key={i} className="whitespace-nowrap">
        {one.split(/( \+ | a )/).map((k, j) => (j % 2 ? <span key={j} className="text-muted">{k}</span> : <kbd key={j}>{k}</kbd>))}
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
    <Dialog title="Atalhos do programa" onClose={onClose} wide>
      <h3 className="text-xs text-accent mb-2">Nesta tela</h3>
      {list(here)}
      <h3 className="text-xs text-accent mb-2">No resto do programa</h3>
      {list(others)}
      <p className="text-xs text-muted">As teclas de uma letra só não valem enquanto você escreve em um campo.</p>
    </Dialog>
  );
}
