// Testa quando o painel chama a API sozinho -- e quando para.
//
// Cada chamada da pagina vira uma invocacao de Lambda, e o plano gratuito da AWS
// tem teto mensal: uma aba esquecida aberta nao pode gastar o mes inteiro. O
// painel.js nao tem build nem modulo, entao ele e carregado aqui num contexto
// isolado do Node, com um "navegador" falso (documento, relogio, fetch) que
// deixa o teste avancar o tempo sem esperar.
//
//     node --test web/
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const CODIGO = fs.readFileSync(new URL('./painel.js', import.meta.url), 'utf8');
const soltar = () => new Promise((resolver) => setImmediate(resolver));

function criarAmbiente({ fetchFalso } = {}) {
  let agora = 1_000_000;
  let proximoId = 1;
  const timers = new Map();
  const ouvintes = {};
  const pedidos = [];
  const cabecalhos = [];
  const elementos = {};

  const criarElemento = (classesIniciais = []) => {
    const classes = new Set(classesIniciais);
    const escutas = {};
    return {
      className: '',
      textContent: '',
      value: '',
      classList: {
        add: (c) => classes.add(c),
        remove: (c) => classes.delete(c),
        contains: (c) => classes.has(c),
      },
      addEventListener: (nome, fn) => (escutas[nome] ??= []).push(fn),
      disparar: (nome, evento = { preventDefault() {} }) =>
        (escutas[nome] ?? []).forEach((fn) => fn(evento)),
      focus() {},
      append() {},
      replaceChildren() {},
      querySelector: () => null,
    };
  };
  const documento = {
    hidden: false,
    getElementById: (id) =>
      (elementos[id] ??= criarElemento(id === 'tela-de-chave' ? ['oculto'] : [])),
    createElement: () => criarElemento(),
    addEventListener: (nome, fn) => (ouvintes[nome] ??= []).push(fn),
  };

  class DataFalsa extends Date {
    constructor(...argumentos) {
      if (argumentos.length) super(...argumentos);
      else super(agora);
    }
    static now() {
      return agora;
    }
  }

  const contexto = vm.createContext({
    document: documento,
    Date: DataFalsa,
    encodeURIComponent,
    fetch: async (url, opcoes = {}) => {
      pedidos.push(url);
      cabecalhos.push(opcoes.headers ?? {});
      if (fetchFalso) return fetchFalso(url, opcoes);
      return { ok: true, status: 200, json: async () => [] };
    },
    setTimeout: (fn, ms) => {
      const id = proximoId++;
      timers.set(id, { em: agora + ms, fn });
      return id;
    },
    clearTimeout: (id) => timers.delete(id),
  });
  vm.runInContext(CODIGO, contexto);

  return {
    documento,
    pedidos,
    cabecalhos,
    elementos,
    cabecalho: () => elementos.atualizacao.textContent,
    constante: (nome) => vm.runInContext(nome, contexto),
    disparar: (nome) => (ouvintes[nome] ?? []).forEach((fn) => fn()),
    async avancar(ms) {
      const fim = agora + ms;
      for (;;) {
        const devidos = [...timers.entries()]
          .filter(([, t]) => t.em <= fim)
          .sort((a, b) => a[1].em - b[1].em);
        if (!devidos.length) break;
        const [id, t] = devidos[0];
        timers.delete(id);
        agora = Math.max(agora, t.em);
        t.fn();
        await soltar();
      }
      agora = fim;
    },
  };
}

test('busca ao abrir e depois a cada intervalo', async () => {
  const a = criarAmbiente();
  await soltar();
  assert.equal(a.pedidos.length, 1);

  const intervalo = a.constante('INTERVALO_DE_ATUALIZACAO_MS');
  await a.avancar(intervalo - 1);
  assert.equal(a.pedidos.length, 1);
  await a.avancar(1);
  assert.equal(a.pedidos.length, 2);
});

test('aba em segundo plano nao chama a API, e ao voltar atualiza na hora', async () => {
  const a = criarAmbiente();
  await soltar();
  const antes = a.pedidos.length;

  a.documento.hidden = true;
  a.disparar('visibilitychange');
  await a.avancar(60 * 60 * 1000);
  assert.equal(a.pedidos.length, antes, 'uma hora escondida nao pode gerar chamada');

  a.documento.hidden = false;
  a.disparar('visibilitychange');
  await soltar();
  assert.equal(a.pedidos.length, antes + 1);
});

test('sem ninguem mexer, para de atualizar e avisa', async () => {
  const a = criarAmbiente();
  await soltar();
  const limite = a.constante('INATIVIDADE_MAXIMA_MS');

  await a.avancar(limite + 60_000);
  const quandoParou = a.pedidos.length;
  const intervalo = a.constante('INTERVALO_DE_ATUALIZACAO_MS');
  // Antes de parar so pode ter havido uma chamada por intervalo, dentro do prazo.
  assert.ok(quandoParou <= Math.ceil(limite / intervalo) + 1, `chamadas demais: ${quandoParou}`);
  assert.match(a.cabecalho(), /pausada/);

  await a.avancar(24 * 60 * 60 * 1000);
  assert.equal(a.pedidos.length, quandoParou, 'um dia parada nao pode gerar chamada');
});

test('depois de pausada, qualquer movimento retoma na hora', async () => {
  const a = criarAmbiente();
  await soltar();
  await a.avancar(a.constante('INATIVIDADE_MAXIMA_MS') + 60_000);
  const quandoParou = a.pedidos.length;

  a.disparar('pointermove');
  await soltar();
  assert.equal(a.pedidos.length, quandoParou + 1);

  await a.avancar(a.constante('INTERVALO_DE_ATUALIZACAO_MS'));
  assert.equal(a.pedidos.length, quandoParou + 2, 'e segue atualizando sozinha');
});

test('quem esta usando a pagina nao a ve parar', async () => {
  const a = criarAmbiente();
  await soltar();
  const limite = a.constante('INATIVIDADE_MAXIMA_MS');

  for (let i = 0; i < 6; i++) {
    await a.avancar(limite / 2);
    a.disparar('keydown');
  }
  assert.doesNotMatch(a.cabecalho(), /pausada/);
  const antes = a.pedidos.length;
  await a.avancar(a.constante('INTERVALO_DE_ATUALIZACAO_MS'));
  assert.equal(a.pedidos.length, antes + 1);
});

test('API lenta nao acumula chamadas em cima de chamadas', async () => {
  let liberar;
  const trava = new Promise((resolver) => (liberar = resolver));
  const a = criarAmbiente({ fetchFalso: () => trava });
  await soltar();
  assert.equal(a.pedidos.length, 1);

  a.disparar('pointermove');
  await a.avancar(5 * 60 * 1000);
  assert.equal(a.pedidos.length, 1, 'enquanto a primeira nao volta, nenhuma outra sai');

  liberar({ ok: true, status: 200, json: async () => [] });
  await soltar();
  await a.avancar(a.constante('INTERVALO_DE_ATUALIZACAO_MS'));
  assert.ok(a.pedidos.length >= 2);
});

// --- tela de chave (instancia privada) -----------------------------------
// A API privada responde 401 sem a chave. A pagina tem de pedir a chave, guardar
// so na memoria, nao consultar enquanto espera e voltar a pedir se a chave nao confere.
const CHAVE_CERTA = 'chave-certa-0123456789abcdef';

function exigeAChave(chave) {
  return (url, opcoes) => {
    const enviada = (opcoes.headers ?? {})['X-Chave-Leitura'];
    if (enviada !== chave) {
      return { ok: false, status: 401, json: async () => ({}) };
    }
    return { ok: true, status: 200, json: async () => [] };
  };
}

test('sem a API pedir chave, a tela de chave continua escondida e nenhum cabecalho e enviado', async () => {
  const a = criarAmbiente();
  await soltar();
  assert.ok(a.elementos['tela-de-chave'].classList.contains('oculto'));
  assert.ok(a.cabecalhos.every((h) => !('X-Chave-Leitura' in h)));
});

test('401 abre a tela de chave e a pagina para de consultar enquanto espera', async () => {
  const a = criarAmbiente({ fetchFalso: exigeAChave(CHAVE_CERTA) });
  await soltar();
  assert.ok(!a.elementos['tela-de-chave'].classList.contains('oculto'));
  assert.equal(a.pedidos.length, 1);
  await a.avancar(60 * 60 * 1000);
  assert.equal(a.pedidos.length, 1, 'uma hora esperando a chave nao pode gerar chamada');
  assert.match(a.cabecalho(), /aguardando a chave/);
});

test('a chave digitada vai no cabecalho dos pedidos seguintes, sai do campo e fecha a tela', async () => {
  const a = criarAmbiente({ fetchFalso: exigeAChave(CHAVE_CERTA) });
  await soltar();
  a.elementos['campo-chave'].value = `  ${CHAVE_CERTA}  `;
  a.elementos['formulario-chave'].disparar('submit');
  await soltar();
  assert.equal(a.elementos['campo-chave'].value, '');
  assert.ok(a.elementos['tela-de-chave'].classList.contains('oculto'));
  assert.equal(a.cabecalhos.at(-1)['X-Chave-Leitura'], CHAVE_CERTA);
  assert.equal(a.elementos['mensagem-chave'].textContent, '');
});

test('chave que nao confere volta a pedir, avisa e nao fica guardada', async () => {
  const a = criarAmbiente({ fetchFalso: exigeAChave(CHAVE_CERTA) });
  await soltar();
  a.elementos['campo-chave'].value = 'chave-errada-0123456789abcdef';
  a.elementos['formulario-chave'].disparar('submit');
  await soltar();
  assert.ok(!a.elementos['tela-de-chave'].classList.contains('oculto'));
  assert.match(a.elementos['mensagem-chave'].textContent, /nao confere/);
  assert.equal(a.constante('chaveDeLeitura'), null);
});

test('o envio com campo vazio nao consulta a API', async () => {
  const a = criarAmbiente({ fetchFalso: exigeAChave(CHAVE_CERTA) });
  await soltar();
  const antes = a.pedidos.length;
  a.elementos['campo-chave'].value = '   ';
  a.elementos['formulario-chave'].disparar('submit');
  await soltar();
  assert.equal(a.pedidos.length, antes);
});

test('a chave nunca vai para armazenamento do navegador nem para o HTML', async () => {
  // Procura o uso (localStorage.x, document.cookie...), nao a palavra: o comentario
  // do proprio arquivo cita localStorage para dizer que a chave nao vai la.
  assert.doesNotMatch(CODIGO, /(localStorage|sessionStorage)\s*[.[]|document\.cookie|indexedDB\./);
  const html = fs.readFileSync(new URL('./index.html', import.meta.url), 'utf8');
  assert.match(html, /id="campo-chave" type="password"/);
  assert.doesNotMatch(html, /value="[^"]*chave/i);
});
