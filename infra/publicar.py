#!/usr/bin/env python3
"""Publica a pagina publica (e o disjuntor) na AWS, sem digitar nada no meio.

Antes, cada deploy da pagina era uma sequencia de comandos com valores que mudam
toda vez: o numero da conta (que entra no nome do bucket), o endereco da API (que
vai embutido no painel.js) e o nome do arquivo novo dentro do bucket. Aqui tudo
isso e descoberto sozinho.

NA PAGINA NAO HA SEGREDO. A "chave" que o deploy pede (ChaveDoCodigo) e so o NOME do
arquivo dentro do bucket. Ele leva data e hora porque o CloudFormation so troca o
codigo da Lambda se esse nome mudar: reenviar com o mesmo nome nao atualiza nada.
Nenhuma chave de API, de leitura ou de aplicacao passa por ali.

O alvo "demo" e a excecao: ele sorteia a chave de publicacao da aplicacao de
exemplo, entrega a API e ao publicador, e nao a mostra nem a grava em arquivo.
Rodar de novo troca a chave.

SO A INSTANCIA PUBLICA. Nao ha opcao de ambiente de proposito: a privada tem
chaves proprias e um perfil que nao pode ir num jar publicado por engano.

Depois de publicar, o script confere que o que esta no ar e o que acabou de ser
montado -- "o deploy rodou" nao e o mesmo que "a pagina mudou".

Uso:
    python infra/publicar.py pagina
    python infra/publicar.py disjuntor     # o e-mail vem de EMAIL_DE_AVISO
    python infra/publicar.py demo          # eventos de exemplo, com chave nova
"""
import argparse
import contextlib
import datetime
import io
import os
import pathlib
import re
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.request

AQUI = pathlib.Path(__file__).resolve().parent
RAIZ = AQUI.parent
sys.path.insert(0, str(AQUI))
import preparar_pagina  # noqa: E402  (fica ao lado deste arquivo)

AMBIENTE = "publico"
REGIAO = os.environ.get("AWS_REGION", "us-east-1")
PILHA_API = f"sentinela-{AMBIENTE}-api"
PILHA_PAGINA = f"sentinela-{AMBIENTE}-pagina"
PILHA_DISJUNTOR = f"sentinela-{AMBIENTE}-disjuntor"
PILHA_DEMO = f"sentinela-{AMBIENTE}-publicador-demo"

URL_DE_LAMBDA = re.compile(r"^https://[a-z0-9]+\.lambda-url\.[a-z0-9-]+\.on\.aws/?$")
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def limpar(texto):
    """Esconde o que nao deve parar num log: numero de conta e endereco de Lambda."""
    texto = re.sub(r"\b\d{12}\b", "<conta>", texto)
    return re.sub(r"[a-z0-9]+\.lambda-url\.[a-z0-9-]+\.on\.aws", "<endereco>", texto)


def executar_de_verdade(comando, cwd=None):
    resultado = subprocess.run(comando, cwd=cwd, capture_output=True, text=True)
    if resultado.returncode:
        cauda = limpar((resultado.stderr or resultado.stdout)[-900:])
        sys.exit(f"falhou: {' '.join(comando[:3])} ...\n{cauda}")
    return resultado.stdout


def baixar_de_verdade(url):
    with urllib.request.urlopen(url, timeout=20) as resposta:
        return resposta.read().decode("utf-8")


def saida_da_pilha(executar, pilha, chave):
    consulta = f"Stacks[0].Outputs[?OutputKey=='{chave}'].OutputValue"
    return executar(["aws", "cloudformation", "describe-stacks", "--stack-name", pilha,
                     "--region", REGIAO, "--query", consulta, "--output", "text"]).strip()


def nome_do_bucket(conta):
    # Mesmo padrao do implantar.sh: o numero da conta torna o nome unico no mundo.
    return f"sentinela-{AMBIENTE}-codigo-{conta}"


def chave_do_jar(agora):
    return f"pagina/sentinela-pagina-{agora:%Y%m%d-%H%M%S}.jar"


def implantar(executar, pilha, comando):
    """Roda o deploy; limpa antes uma pilha que ficou pela metade e explica se falhar.

    Uma pilha que falha ao ser CRIADA fica em ROLLBACK_COMPLETE, vazia e inutil, e a
    AWS recusa qualquer atualizacao nela: precisa ser removida antes de tentar de
    novo. E o "Failed to create/update the stack" do deploy nao diz o motivo; o
    motivo esta nos eventos da pilha."""
    pela_metade = executar(["aws", "cloudformation", "list-stacks", "--region", REGIAO,
                            "--stack-status-filter", "ROLLBACK_COMPLETE",
                            "--query", f"StackSummaries[?StackName=='{pilha}'].StackName",
                            "--output", "text"]).strip()
    if pela_metade:
        print(f"a pilha {pilha} ficou de uma tentativa que falhou (vazia); removendo antes de tentar de novo...")
        executar(["aws", "cloudformation", "delete-stack", "--stack-name", pilha, "--region", REGIAO])
        executar(["aws", "cloudformation", "wait", "stack-delete-complete",
                  "--stack-name", pilha, "--region", REGIAO])
    try:
        executar(comando)
    except SystemExit:
        motivo = executar(["aws", "cloudformation", "describe-stack-events", "--stack-name", pilha,
                           "--region", REGIAO, "--query",
                           "StackEvents[?contains(ResourceStatus,'FAILED')].ResourceStatusReason | [0]",
                           "--output", "text"])
        print("motivo da falha: " + limpar(motivo.strip()))
        raise


def publicar_pagina(executar, baixar, agora, esperar=time.sleep, maven=None,
                    preparar=preparar_pagina.preparar, montado=None):
    conta = executar(["aws", "sts", "get-caller-identity", "--query", "Account", "--output", "text"]).strip()
    bucket = nome_do_bucket(conta)

    api = saida_da_pilha(executar, PILHA_API, "UrlPublica").rstrip("/")
    if not URL_DE_LAMBDA.match(api):
        sys.exit("nao achei o endereco da API publica; ela esta no ar?")

    print("1/4 montando a pagina com o endereco da API...")
    with contextlib.redirect_stdout(io.StringIO()):
        preparar(api)

    print("2/4 empacotando...")
    pasta = RAIZ / "pagina"
    comando_maven = maven or [str(pasta / ("mvnw.cmd" if os.name == "nt" else "mvnw")),
                              "-q", "-B", "package", "-DskipTests"]
    executar(comando_maven, cwd=pasta)
    jar = pasta / "target" / "sentinela-pagina-0.0.1-SNAPSHOT.jar"

    chave = chave_do_jar(agora)
    print("3/4 enviando o codigo novo...")
    executar(["aws", "s3", "cp", str(jar), f"s3://{bucket}/{chave}", "--region", REGIAO, "--only-show-errors"])

    print("4/4 atualizando a pagina na AWS...")
    implantar(executar, PILHA_PAGINA, ["aws", "cloudformation", "deploy",
              "--template-file", str(AQUI / "pagina.yaml"),
              "--stack-name", PILHA_PAGINA, "--region", REGIAO,
              "--capabilities", "CAPABILITY_NAMED_IAM", "--no-fail-on-empty-changeset",
              "--parameter-overrides", f"Ambiente={AMBIENTE}", f"BucketDoCodigo={bucket}",
              f"ChaveDoCodigo={chave}"])

    return conferir_no_ar(executar, baixar, esperar,
                          montado or pasta / "src" / "main" / "resources" / "painel.js")


def conferir_no_ar(executar, baixar, esperar, montado):
    url = saida_da_pilha(executar, PILHA_PAGINA, "UrlPublica")
    if not URL_DE_LAMBDA.match(url):
        sys.exit("nao achei o endereco da pagina")
    # No Windows o arquivo montado sai com CRLF e a leitura em texto o converte
    # para LF; o que a Lambda devolve mantem CRLF. Quebra de linha nao e conteudo.
    esperado = montado.read_text(encoding="utf-8").replace("\r\n", "\n")
    for _ in range(6):
        if baixar(url.rstrip("/") + "/painel.js").replace("\r\n", "\n") == esperado:
            print("pronto: a pagina no ar e a que acabou de ser montada.")
            return True
        esperar(5)  # a Lambda leva alguns segundos para trocar de codigo
    sys.exit("o deploy terminou, mas a pagina no ar ainda nao e a nova. "
             "Abra em aba anonima (o navegador guarda o painel.js) e rode de novo se persistir.")


def publicar_disjuntor(executar, email):
    if not EMAIL.match(email or ""):
        sys.exit("defina EMAIL_DE_AVISO com o e-mail que recebe o aviso do disjuntor")
    print("criando ou atualizando o disjuntor...")
    implantar(executar, PILHA_DISJUNTOR, ["aws", "cloudformation", "deploy",
              "--template-file", str(AQUI / "disjuntor.yaml"),
              "--stack-name", PILHA_DISJUNTOR, "--region", REGIAO,
              "--capabilities", "CAPABILITY_NAMED_IAM", "--no-fail-on-empty-changeset",
              "--parameter-overrides", f"Ambiente={AMBIENTE}", f"EmailDeAviso={email}"])
    print("pronto. Se for a primeira vez, confirme o e-mail que a AWS mandou: sem isso o aviso "
          "nao chega (o disjuntor desarma do mesmo jeito).")


def publicar_demo(executar, sortear=lambda: secrets.token_urlsafe(32)):
    conta = executar(["aws", "sts", "get-caller-identity", "--query", "Account", "--output", "text"]).strip()
    bucket = nome_do_bucket(conta)
    api = saida_da_pilha(executar, PILHA_API, "UrlPublica").rstrip("/")
    if not URL_DE_LAMBDA.match(api):
        sys.exit("nao achei o endereco da API publica; ela esta no ar?")
    chave = sortear()

    print("1/3 trocando a chave na API...")
    # Parametro nao citado mantem o valor anterior: codigo e CORS nao mudam.
    implantar(executar, PILHA_API, ["aws", "cloudformation", "deploy",
              "--template-file", str(AQUI / "api.yaml"),
              "--stack-name", PILHA_API, "--region", REGIAO,
              "--capabilities", "CAPABILITY_NAMED_IAM", "--no-fail-on-empty-changeset",
              "--parameter-overrides", f"ChaveDaDemonstracao={chave}"])

    with tempfile.TemporaryDirectory() as pasta:
        empacotado = str(pathlib.Path(pasta) / "publicador-demo.yaml")
        print("2/3 empacotando o publicador...")
        executar(["aws", "cloudformation", "package",
                  "--template-file", str(AQUI / "publicador-demo.yaml"),
                  "--s3-bucket", bucket, "--s3-prefix", "publicador-demo",
                  "--output-template-file", empacotado, "--region", REGIAO])
        print("3/3 criando ou atualizando o publicador...")
        implantar(executar, PILHA_DEMO, ["aws", "cloudformation", "deploy",
                  "--template-file", empacotado,
                  "--stack-name", PILHA_DEMO, "--region", REGIAO,
                  "--capabilities", "CAPABILITY_NAMED_IAM", "--no-fail-on-empty-changeset",
                  "--parameter-overrides", f"UrlDaApi={api}", f"ChaveDaDemonstracao={chave}"])
    print("pronto. A primeira rodada sai em ate 30 minutos.")


def principal(argv=None):
    parser = argparse.ArgumentParser(description="Publica a instancia publica na AWS.")
    parser.add_argument("alvo", choices=["pagina", "disjuntor", "demo"])
    args = parser.parse_args(argv)
    if args.alvo == "pagina":
        publicar_pagina(executar_de_verdade, baixar_de_verdade, datetime.datetime.now())
    elif args.alvo == "demo":
        publicar_demo(executar_de_verdade)
    else:
        publicar_disjuntor(executar_de_verdade, os.environ.get("EMAIL_DE_AVISO", "").strip())


if __name__ == "__main__":
    principal()
