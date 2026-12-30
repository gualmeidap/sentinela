'use strict';

/*
 * A pagina do painel.
 *
 * Sem framework, de proposito: o que vai para o S3 e arquivo estatico servido
 * direto pelo CloudFront. Nao ha build, nao ha node_modules, nao ha nada para
 * quebrar entre escrever e publicar.
 *
 * Toda a inteligencia -- calculo de fita, percentual, estado de bloco,
 * agregacao de evento por motivo -- ficou na API. A pagina so desenha o que
 * recebe. Se a regra estivesse aqui, ela precisaria ser reescrita e testada de
 * novo em qualquer outro consumidor.
 */

// Em producao isto vira o dominio da API na EC2.
const API = 'http://localhost:8080';
const INTERVALO_DE_ATUALIZACAO_MS = 30000;

// A pagina so se atualiza sozinha enquanto alguem esta olhando para ela. Cada
// atualizacao faz ~7 chamadas a API (que e uma Lambda), e o plano gratuito da
// AWS tem 1 milhao de chamadas por mes: uma unica aba esquecida aberta gastaria
// de 300 mil a 600 mil. Entao a atualizacao para quando a aba vai para segundo
// plano e quando ninguem mexe na pagina por este tempo; qualquer movimento
// retoma na hora.
const INATIVIDADE_MAXIMA_MS = 10 * 60 * 1000;

const painel = document.getElementById('painel');
const aviso = document.getElementById('aviso');
const atualizacao = document.getElementById('atualizacao');
const telaDeChave = document.getElementById('tela-de-chave');
const formularioChave = document.getElementById('formulario-chave');
const campoChave = document.getElementById('campo-chave');
const mensagemChave = document.getElementById('mensagem-chave');

// A chave de leitura so existe na memoria desta aba: nunca vai para o HTML, para
// localStorage nem para a URL. Some ao fechar a aba.
let chaveDeLeitura = null;
// Enquanto a tela de chave esta aberta, a pagina nao consulta a API: sem isso, cada
// 30 s seriam chamadas recusadas, e cada uma e cobrada.
let aguardandoChave = false;

class ChaveNecessaria extends Error {
  constructor(enviada) {
    super('chave de leitura');
    this.enviada = enviada;
  }
}

async function buscarJson(caminho) {
  const cabecalhos = chaveDeLeitura ? { 'X-Chave-Leitura': chaveDeLeitura } : {};
  const resposta = await fetch(API + caminho, { headers: cabecalhos });
  if (resposta.status === 401) {
    throw new ChaveNecessaria(chaveDeLeitura !== null);
  }
  if (!resposta.ok) {
    throw new Error('a API respondeu ' + resposta.status + ' em ' + caminho);
  }
  return resposta.json();
}

async function carregar() {
  try {
    const sistemas = await buscarJson('/sistemas');
    const caminho = (sistema, recurso) =>
      '/sistemas/' + encodeURIComponent(sistema.id) + '/' + recurso;

    // Promise.all dispara tudo em paralelo e espera o conjunto. Em serie, tres
    // sistemas custariam seis viagens somadas.
    const [fitas, eventos] = await Promise.all([
      Promise.all(sistemas.map((s) => buscarJson(caminho(s, 'disponibilidade')))),
      Promise.all(sistemas.map((s) => buscarJson(caminho(s, 'eventos')))),
    ]);

    desenhar(sistemas, fitas, eventos);
    esconderAviso();
    atualizacao.textContent = 'atualizado as ' + hora(new Date());
  } catch (erro) {
    if (erro instanceof ChaveNecessaria) {
      pedirChave(erro.enviada);
      return;
    }
    mostrarAviso(erro.message);
  }
}

function desenhar(sistemas, fitas, eventos) {
  painel.replaceChildren(
    ...sistemas.map((sistema, i) => cartao(sistema, fitas[i], eventos[i]))
  );
}

function cartao(sistema, fita, eventos) {
  const artigo = elemento('article', 'cartao');

  const topo = elemento('div', 'cartao-topo');
  topo.append(
    elemento('span', 'indicador ' + classeDaSituacao(sistema.situacao)),
    identidade(sistema),
    numeros(sistema, fita)
  );

  artigo.append(topo, desenharFita(fita), eixo(fita), secaoDeEventos(eventos));
  return artigo;
}

function identidade(sistema) {
  const bloco = elemento('div', 'cartao-identidade');
  bloco.append(elemento('h2', null, sistema.nome));
  // Sistema que so publica evento nao declara endereco, e a instancia privada
  // nao declara nenhum: endereco interno nao vai para uma tela publica.
  if (sistema.url) {
    bloco.append(elemento('p', 'url', sistema.url));
  }
  return bloco;
}

function numeros(sistema, fita) {
  const bloco = elemento('div', 'cartao-numeros');
  const tempo = sistema.tempoRespostaMs === null || sistema.tempoRespostaMs === undefined
    ? '--'
    : sistema.tempoRespostaMs + ' ms';
  bloco.append(
    elemento('p', 'tempo', tempo),
    elemento('p', 'percentual', resumo(fita))
  );
  return bloco;
}

/*
 * percentual nulo nao e zero: significa que nao houve verificacao nenhuma na
 * janela. Escrever "0%" aqui anunciaria uma queda que ninguem mediu.
 */
function resumo(fita) {
  if (fita.percentual === null || fita.percentual === undefined) {
    return 'sem medicao em 24h';
  }
  return numero(fita.percentual) + '% em 24h';
}

function desenharFita(fita) {
  const faixa = elemento('div', 'fita');
  faixa.append(...fita.blocos.map(bloco));
  return faixa;
}

function bloco(dados) {
  const quadrado = elemento('div', 'bloco ' + dados.estado.toLowerCase().replace('_', '-'));
  quadrado.title = descricaoDoBloco(dados);
  return quadrado;
}

function descricaoDoBloco(dados) {
  const quando = hora(new Date(dados.inicio));
  if (dados.verificacoes === 0) {
    return quando + ' - sem verificacao';
  }
  const falhas = dados.falhas === 0
    ? 'nenhuma falha'
    : dados.falhas + (dados.falhas === 1 ? ' falha' : ' falhas');
  return quando + ' - ' + dados.verificacoes + ' verificacoes, ' + falhas;
}

function eixo(fita) {
  const linha = elemento('div', 'eixo');
  linha.append(
    elemento('span', null, hora(new Date(fita.inicio))),
    elemento('span', null, '12h atras'),
    elemento('span', null, 'agora')
  );
  return linha;
}

/*
 * A metade que diferencia o portal: o que o sistema fez, nao so se respondeu.
 *
 * Sistema sem evento nenhum recebe uma linha discreta em vez de secao vazia --
 * a maioria dos sistemas monitorados nunca vai publicar evento, e nao faz
 * sentido reservar espaco para isso em todos os cartoes.
 */
function secaoDeEventos(eventos) {
  const secao = elemento('section', 'eventos');
  const hoje = eventos.hoje;

  if (hoje.total === 0) {
    secao.append(elemento('p', 'eventos-vazio', 'Sem eventos publicados hoje.'));
    return secao;
  }

  const cabecalho = elemento('div', 'eventos-cabecalho');
  cabecalho.append(
    elemento('h3', null, 'Eventos de hoje'),
    contagemGeral(hoje)
  );
  secao.append(cabecalho, listaDeTipos(hoje.tipos));

  if (eventos.ultimos.length > 0) {
    secao.append(ultimosEventos(eventos.ultimos));
  }
  return secao;
}

function contagemGeral(hoje) {
  const linha = elemento('p', 'eventos-total');
  linha.append(
    elemento('strong', null, String(hoje.total)),
    elemento('span', null, ' eventos - '),
    elemento('strong', 'ok', String(hoje.sucessos)),
    elemento('span', null, ' sucesso, '),
    elemento('strong', hoje.falhas > 0 ? 'ruim' : null, String(hoje.falhas)),
    elemento('span', null, ' falha')
  );
  return linha;
}

function listaDeTipos(tipos) {
  const lista = elemento('ul', 'tipos');
  lista.append(...tipos.map(linhaDeTipo));
  return lista;
}

function linhaDeTipo(tipo) {
  const item = elemento('li');
  const contagem = elemento('span', 'tipo-contagem');
  contagem.append(
    elemento('strong', 'ok', String(tipo.sucessos)),
    elemento('span', null, ' sucesso, '),
    elemento('strong', tipo.falhas > 0 ? 'ruim' : null, String(tipo.falhas)),
    elemento('span', null, ' falha')
  );

  item.append(elemento('span', 'tipo-nome', tipo.tipo), contagem);

  // "3 falhas" nao ajuda ninguem; "3 falhas, todas pela mesma dependencia fora
  // do ar" aponta para onde olhar. Por isso o motivo aparece junto, e nao
  // escondido atras de um clique.
  const motivos = Object.entries(tipo.falhasPorMotivo);
  if (motivos.length > 0) {
    item.append(elemento('span', 'motivos',
      motivos.map(([motivo, quantas]) => motivo + ' x' + quantas).join('  ·  ')));
  }
  return item;
}

function ultimosEventos(eventos) {
  const bloco = elemento('details', 'ultimos');
  bloco.append(elemento('summary', null, 'Ultimos ' + eventos.length + ' eventos'));

  const lista = elemento('ul');
  lista.append(...eventos.map((evento) => {
    const item = elemento('li');
    item.append(
      elemento('span', 'evento-hora', hora(new Date(evento.ocorridoEm))),
      elemento('span', 'evento-tipo', evento.tipo),
      elemento('span', 'evento-resultado ' + evento.resultado.toLowerCase(),
        evento.resultado === 'SUCESSO' ? 'sucesso' : 'falha'),
      elemento('span', 'evento-motivo', detalheDoEvento(evento))
    );
    return item;
  }));

  bloco.append(lista);
  return bloco;
}

/*
 * Motivo e contexto dividem a ultima coluna. O contexto e o que diz *onde*
 * (qual campus, qual camera) -- a API ja devolvia, mas a tela nao mostrava, e
 * "falha sem_quadros" sem dizer de qual camera deixa a pergunta no ar.
 */
function detalheDoEvento(evento) {
  const partes = evento.motivo ? [evento.motivo] : [];
  for (const [chave, valor] of Object.entries(evento.contexto || {})) {
    partes.push(chave + ': ' + valor);
  }
  return partes.join('  ·  ');
}

function classeDaSituacao(situacao) {
  if (situacao === 'NO_AR') return 'no-ar';
  if (situacao === 'FORA_DO_AR') return 'fora-do-ar';
  return 'sem-dado';
}

/*
 * O texto entra por textContent, nunca por innerHTML. Nome de sistema, tipo e
 * motivo vem de configuracao e de sistemas externos; concatenar isso em HTML
 * seria abrir a porta para script injetado por quem publica evento.
 */
function elemento(tag, classe, texto) {
  const no = document.createElement(tag);
  if (classe) no.className = classe;
  if (texto !== undefined && texto !== null) no.textContent = texto;
  return no;
}

function hora(data) {
  return data.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });
}

function numero(valor) {
  return valor.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function mostrarAviso(mensagem) {
  aviso.textContent = 'Nao foi possivel falar com a API (' + mensagem
    + '). Confira se ela esta rodando em ' + API
    + ' e se a origem desta pagina esta em sentinela.origens-permitidas.';
  aviso.classList.remove('oculto');
  atualizacao.textContent = 'sem conexao';

  // Tira o "Buscando sistemas...", que deixou de ser verdade. Os cartoes ja
  // desenhados ficam onde estao de proposito: diante de uma falha de rede, a
  // ultima leitura conhecida junto do aviso informa mais do que a tela em
  // branco -- desde que o cabecalho diga que a atualizacao parou, e ele diz.
  const esqueleto = painel.querySelector('.esqueleto');
  if (esqueleto) {
    esqueleto.remove();
  }
}

function esconderAviso() {
  aviso.classList.add('oculto');
}

let temporizador = null;
let emAndamento = false;
let ultimaAtividade = Date.now();

function deveAtualizar() {
  return !document.hidden && !aguardandoChave && Date.now() - ultimaAtividade < INATIVIDADE_MAXIMA_MS;
}

// Um ciclo: atualiza e so entao marca o proximo. setTimeout encadeado, e nao
// setInterval, para que uma API lenta nunca acumule chamadas em cima de
// chamadas ainda em andamento.
async function ciclo() {
  temporizador = null;
  if (emAndamento) {
    return;
  }
  if (!deveAtualizar()) {
    mostrarPausa();
    return;
  }
  emAndamento = true;
  try {
    await carregar();
  } finally {
    emAndamento = false;
  }
  agendar();
}

function agendar() {
  if (temporizador !== null) {
    return;
  }
  if (!deveAtualizar()) {
    mostrarPausa();
    return;
  }
  temporizador = setTimeout(ciclo, INTERVALO_DE_ATUALIZACAO_MS);
}

function mostrarPausa() {
  if (aguardandoChave) {
    atualizacao.textContent = 'aguardando a chave de leitura';
    return;
  }
  // Aba escondida: ninguem esta lendo, nao ha o que dizer.
  if (!document.hidden) {
    atualizacao.textContent = 'atualizacao pausada por inatividade - mexa na pagina para retomar';
  }
}

// Qualquer sinal de que ha gente ai. Se a atualizacao estava pausada, volta na
// hora (e ja busca dados novos); se ja esta rodando, so renova o relogio.
function registrarAtividade() {
  ultimaAtividade = Date.now();
  if (temporizador === null && !emAndamento) {
    ciclo();
  }
}

for (const nome of ['pointerdown', 'pointermove', 'keydown', 'wheel', 'touchstart']) {
  document.addEventListener(nome, registrarAtividade, { passive: true });
}

document.addEventListener('visibilitychange', () => {
  if (document.hidden) {
    clearTimeout(temporizador);
    temporizador = null;
  } else {
    registrarAtividade();
  }
});

function pedirChave(erradaAntes) {
  chaveDeLeitura = null;
  aguardandoChave = true;
  mensagemChave.textContent = erradaAntes ? 'Chave nao confere. Tente de novo.' : '';
  telaDeChave.classList.remove('oculto');
  campoChave.focus();
  mostrarPausa();
}

formularioChave.addEventListener('submit', (evento) => {
  evento.preventDefault();
  const digitada = campoChave.value.trim();
  campoChave.value = '';   // o campo nao guarda a chave depois do envio
  if (!digitada) {
    return;
  }
  chaveDeLeitura = digitada;
  aguardandoChave = false;
  mensagemChave.textContent = '';
  telaDeChave.classList.add('oculto');
  registrarAtividade();
});

painel.append(elemento('p', 'esqueleto', 'Buscando sistemas...'));
ciclo();
