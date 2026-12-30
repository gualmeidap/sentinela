"""Publica eventos de exemplo na instancia PUBLICA do Sentinela.

A demonstracao nao tem sistema de verdade por tras. Sem isto, os cartoes
mostram "0 eventos" e a metade que diferencia o portal fica invisivel.

Os eventos entram pelo mesmo POST /eventos que um sistema real usaria, com
chave, lista fechada e limite por aplicacao -- e nao direto no DynamoDB.

Sao inventados, e a pagina publica diz isso no rodape.

So biblioteca padrao: roda na Lambda sem empacotar dependencia.
"""
import datetime
import json
import os
import random
import urllib.error
import urllib.request

SISTEMA = "portal-servicos"
# Os mesmos codigos da lista fechada em api/src/main/resources/application.yml.
# test_publicador_demo.py falha se os dois divergirem.
TIPOS = ("senha.redefinida", "conta.desbloqueada")
MOTIVOS = ("dependencia_indisponivel", "credencial_invalida", "tempo_esgotado")
CAMPI = ("unidade_1", "unidade_2", "unidade_3")
CANAIS = ("web", "app")

PERCENTUAL_DE_FALHA = 12
MAXIMO_POR_RODADA = 3
# A API fica fria entre visitas e leva ~10 s para subir.
TEMPO_LIMITE_S = 25
CABECALHO_DA_CHAVE = "X-Chave-Aplicacao"


def gerar_evento(sorteio, agora):
    evento = {
        "sistema": SISTEMA,
        "tipo": sorteio.choice(TIPOS),
        "resultado": "sucesso",
        "ocorridoEm": agora.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "contexto": {"campus": sorteio.choice(CAMPI), "canal": sorteio.choice(CANAIS)},
    }
    if sorteio.randrange(100) < PERCENTUAL_DE_FALHA:
        evento["resultado"] = "falha"
        evento["motivo"] = sorteio.choice(MOTIVOS)
    return evento


def enviar(url_da_api, chave, evento, abrir=urllib.request.urlopen):
    requisicao = urllib.request.Request(
        url_da_api.rstrip("/") + "/eventos",
        data=json.dumps(evento).encode("utf-8"),
        headers={"Content-Type": "application/json", CABECALHO_DA_CHAVE: chave},
        method="POST")
    with abrir(requisicao, timeout=TEMPO_LIMITE_S):
        pass


def publicar(url_da_api, chave, sorteio, agora, abrir=urllib.request.urlopen):
    """Envia de 1 a 3 eventos e devolve quantos a API aceitou.

    Para na primeira recusa ou falha de rede: se a API esta fora, desligada
    pelo disjuntor ou recusando a chave, insistir so gasta invocacao.
    """
    aceitos = 0
    for _ in range(sorteio.randint(1, MAXIMO_POR_RODADA)):
        try:
            enviar(url_da_api, chave, gerar_evento(sorteio, agora), abrir)
        except urllib.error.HTTPError as erro:
            # So o status: a chave nunca vai para o log.
            print(f"a API recusou o evento: HTTP {erro.code}")
            break
        except OSError as erro:
            print(f"sem resposta da API: {type(erro).__name__}")
            break
        aceitos += 1
    return aceitos


def manipular(evento, contexto):
    aceitos = publicar(os.environ["URL_DA_API"], os.environ["CHAVE_DA_DEMO"],
                       random.Random(), datetime.datetime.now(datetime.timezone.utc))
    print(f"{aceitos} evento(s) de exemplo aceito(s)")
    if aceitos == 0:
        # Aparece como erro nas metricas da Lambda, em vez de sumir calado.
        raise RuntimeError("nenhum evento aceito nesta rodada")
    return {"aceitos": aceitos}
