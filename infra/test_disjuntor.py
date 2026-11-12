"""Testa o disjuntor das funcoes publicas (infra/disjuntor.yaml).

O codigo da Lambda mora dentro do template, entao o teste o extrai de la: o que
roda aqui e exatamente o que subiria para a AWS. O boto3 e trocado por um
falso, que so anota o que foi pedido.
"""
import contextlib
import io
import json
import os
import pathlib
import re
import sys
import types
import unittest

TEMPLATE = pathlib.Path(__file__).resolve().parent / "disjuntor.yaml"

FUNCOES = "sentinela-publico-api,sentinela-publico-pagina"
ALARMES = ("sentinela-publico-api-rajada,sentinela-publico-api-sustentado,"
           "sentinela-publico-pagina-rajada,sentinela-publico-pagina-sustentado")
TOPICO = "topico-de-exemplo"   # o handler so repassa o valor que a AWS lhe der


def extrair_codigo(texto):
    linhas = texto.splitlines()
    inicio = next(i for i, l in enumerate(linhas) if l.strip() == "ZipFile: |")
    recuo = len(linhas[inicio]) - len(linhas[inicio].lstrip())
    corpo = []
    for linha in linhas[inicio + 1:]:
        if linha.strip() and len(linha) - len(linha.lstrip()) <= recuo:
            break
        corpo.append(linha)
    primeiro = next(l for l in corpo if l.strip())
    tira = len(primeiro) - len(primeiro.lstrip())
    return "\n".join(l[tira:] for l in corpo)


class ClienteLambdaFalso:
    def __init__(self):
        self.pedidos = []

    def put_function_concurrency(self, **argumentos):
        self.pedidos.append(argumentos)


class ClienteSnsFalso:
    def __init__(self, falha=None):
        self.publicacoes = []
        self.falha = falha

    def publish(self, **argumentos):
        if self.falha:
            raise self.falha
        self.publicacoes.append(argumentos)


def carregar_handler(clientes):
    falso = types.ModuleType("boto3")
    falso.client = lambda nome: clientes[nome]
    anterior = sys.modules.get("boto3")
    sys.modules["boto3"] = falso
    try:
        espaco = {}
        exec(extrair_codigo(TEMPLATE.read_text(encoding="utf-8")), espaco)
    finally:
        if anterior is None:
            del sys.modules["boto3"]
        else:
            sys.modules["boto3"] = anterior
    return espaco["handler"]


def mensagem_sns(**alarme):
    return {"Records": [{"Sns": {"Message": json.dumps(alarme)}}]}


class DisjuntorTest(unittest.TestCase):
    def preparar(self, sns=None):
        self.lambda_ = ClienteLambdaFalso()
        self.sns = sns or ClienteSnsFalso()
        self.handler = carregar_handler({"lambda": self.lambda_, "sns": self.sns})

    def setUp(self):
        self.preparar()
        os.environ.update(FUNCOES=FUNCOES, ALARMES=ALARMES, TOPICO=TOPICO)
        for nome in ("FUNCOES", "ALARMES", "TOPICO"):
            self.addCleanup(os.environ.pop, nome, None)

    def chamar(self, evento):
        with contextlib.redirect_stdout(io.StringIO()):   # o handler registra no log
            self.handler(evento, None)

    def test_alarme_de_volume_desliga_as_duas_funcoes(self):
        self.chamar(mensagem_sns(AlarmName="sentinela-publico-api-rajada", NewStateValue="ALARM"))
        self.assertEqual(
            self.lambda_.pedidos,
            [{"FunctionName": "sentinela-publico-api", "ReservedConcurrentExecutions": 0},
             {"FunctionName": "sentinela-publico-pagina", "ReservedConcurrentExecutions": 0}])

    def test_depois_de_desligar_avisa_por_email_como_religar(self):
        self.chamar(mensagem_sns(AlarmName="sentinela-publico-api-rajada", NewStateValue="ALARM"))
        (aviso,) = self.sns.publicacoes
        self.assertEqual(aviso["TopicArn"], TOPICO)
        self.assertIn("DESLIGADA", aviso["Subject"])
        self.assertIn("sentinela-publico-api-rajada", aviso["Message"])
        for funcao in FUNCOES.split(","):
            self.assertIn("delete-function-concurrency --function-name " + funcao, aviso["Message"])

    def test_o_proprio_aviso_nao_dispara_o_disjuntor_de_novo(self):
        # O aviso e publicado no mesmo topico em que a funcao esta assinada: se ela
        # reagisse a ele, desligaria de novo a cada aviso.
        self.chamar(mensagem_sns(AlarmName="sentinela-publico-api-rajada", NewStateValue="ALARM"))
        (aviso,) = self.sns.publicacoes
        self.lambda_.pedidos.clear()
        self.chamar({"Records": [{"Sns": {"Message": aviso["Message"]}}]})
        self.assertEqual(self.lambda_.pedidos, [])

    def test_se_o_aviso_falhar_o_corte_ja_valeu_e_nada_quebra(self):
        self.preparar(sns=ClienteSnsFalso(falha=RuntimeError("sem permissao")))
        self.chamar(mensagem_sns(AlarmName="sentinela-publico-api-rajada", NewStateValue="ALARM"))
        self.assertEqual(len(self.lambda_.pedidos), 2)

    def test_o_alarme_de_falha_do_proprio_disjuntor_so_avisa_e_nao_desliga(self):
        self.chamar(mensagem_sns(AlarmName="sentinela-publico-disjuntor-falhou", NewStateValue="ALARM"))
        self.assertEqual(self.lambda_.pedidos, [])
        self.assertEqual(self.sns.publicacoes, [])

    def test_a_volta_ao_normal_nao_desliga_nada(self):
        self.chamar(mensagem_sns(AlarmName="sentinela-publico-api-rajada", NewStateValue="OK"))
        self.assertEqual(self.lambda_.pedidos, [])

    def test_mensagem_estranha_nao_desliga_nada_e_nao_quebra(self):
        for evento in ({}, {"Records": [{}]}, {"Records": [{"Sns": {"Message": "nao e json"}}]},
                       {"Records": [{"Sns": {"Message": "[1, 2]"}}]}):
            self.chamar(evento)
        self.assertEqual(self.lambda_.pedidos, [])


class TemplateTest(unittest.TestCase):
    def setUp(self):
        self.texto = TEMPLATE.read_text(encoding="utf-8")

    def test_so_pode_desligar_a_api_e_a_pagina_publicas(self):
        permissoes = re.findall(r"Action: lambda:PutFunctionConcurrency\s+Resource:((?:\s+- .*)+)", self.texto)
        self.assertEqual(len(permissoes), 1)
        alvos = re.findall(r"function:(sentinela-\$\{Ambiente\}-[a-z]+)", permissoes[0])
        self.assertEqual(sorted(alvos), ["sentinela-${Ambiente}-api", "sentinela-${Ambiente}-pagina"])

    def test_so_pode_publicar_no_proprio_topico(self):
        (recurso,) = re.findall(r"Action: sns:Publish\s+Resource: (.*)", self.texto)
        self.assertTrue(recurso.endswith(':sentinela-${Ambiente}-disjuntor"'), recurso)

    def test_ha_alarme_de_rajada_e_de_hora_para_cada_funcao(self):
        for funcao in ("api", "pagina"):
            for tipo, periodo in (("rajada", 300), ("sustentado", 3600)):
                bloco = re.search(
                    rf'AlarmName: !Sub "sentinela-\$\{{Ambiente\}}-{funcao}-{tipo}"(.*?)\n  [A-Z]', self.texto, re.S)
                self.assertIsNotNone(bloco, f"{funcao}-{tipo}")
                self.assertIn(f"Period: {periodo}", bloco.group(1))
                self.assertIn("AlarmActions", bloco.group(1))

    def test_so_os_quatro_alarmes_de_volume_desligam(self):
        lista = re.search(r'ALARMES: !Sub "([^"]+)"', self.texto).group(1).split(",")
        self.assertEqual(
            sorted(lista),
            sorted(f"sentinela-${{Ambiente}}-{f}-{t}" for f in ("api", "pagina") for t in ("rajada", "sustentado")))

    def test_falha_do_proprio_disjuntor_gera_alarme_que_so_avisa(self):
        bloco = re.search(r'AlarmName: !Sub "sentinela-\$\{Ambiente\}-disjuntor-falhou"(.*?)\n\S', self.texto, re.S)
        self.assertIsNotNone(bloco)
        self.assertIn("MetricName: Errors", bloco.group(1))
        self.assertNotIn("disjuntor-falhou", re.search(r'ALARMES: !Sub "([^"]+)"', self.texto).group(1))

    def test_o_email_nao_tem_valor_padrao_no_repositorio(self):
        parametro = re.search(r"\n  EmailDeAviso:\n(.*?)\n\n", self.texto, re.S).group(1)
        self.assertNotIn("Default:", parametro)


if __name__ == "__main__":
    unittest.main()
