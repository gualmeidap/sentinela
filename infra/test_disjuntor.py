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


class ClienteFalso:
    def __init__(self):
        self.pedidos = []

    def put_function_concurrency(self, **argumentos):
        self.pedidos.append(argumentos)


def carregar_handler(cliente):
    falso = types.ModuleType("boto3")
    falso.client = lambda nome: cliente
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
    def setUp(self):
        self.cliente = ClienteFalso()
        self.handler = carregar_handler(self.cliente)
        os.environ["FUNCOES"] = "sentinela-publico-api,sentinela-publico-pagina"
        self.addCleanup(os.environ.pop, "FUNCOES", None)

    def test_alarme_disparado_desliga_as_duas_funcoes(self):
        with contextlib.redirect_stdout(io.StringIO()):   # o handler registra no log
            self.handler(mensagem_sns(AlarmName="x", NewStateValue="ALARM"), None)
        self.assertEqual(
            self.cliente.pedidos,
            [{"FunctionName": "sentinela-publico-api", "ReservedConcurrentExecutions": 0},
             {"FunctionName": "sentinela-publico-pagina", "ReservedConcurrentExecutions": 0}])

    def test_a_volta_ao_normal_nao_religa_nem_desliga_nada(self):
        self.handler(mensagem_sns(AlarmName="x", NewStateValue="OK"), None)
        self.assertEqual(self.cliente.pedidos, [])

    def test_mensagem_estranha_nao_desliga_nada_e_nao_quebra(self):
        for evento in ({}, {"Records": [{}]}, {"Records": [{"Sns": {"Message": "nao e json"}}]}):
            self.handler(evento, None)
        self.assertEqual(self.cliente.pedidos, [])


class TemplateTest(unittest.TestCase):
    def setUp(self):
        self.texto = TEMPLATE.read_text(encoding="utf-8")

    def test_so_pode_desligar_a_api_e_a_pagina_publicas(self):
        permissoes = re.findall(r"Action: lambda:PutFunctionConcurrency\s+Resource:((?:\s+- .*)+)", self.texto)
        self.assertEqual(len(permissoes), 1)
        alvos = re.findall(r"function:(sentinela-\$\{Ambiente\}-[a-z]+)", permissoes[0])
        self.assertEqual(sorted(alvos), ["sentinela-${Ambiente}-api", "sentinela-${Ambiente}-pagina"])

    def test_ha_alarme_de_rajada_e_de_hora_para_cada_funcao(self):
        for funcao in ("api", "pagina"):
            for tipo, periodo in (("rajada", 300), ("sustentado", 3600)):
                bloco = re.search(
                    rf'AlarmName: !Sub "sentinela-\$\{{Ambiente\}}-{funcao}-{tipo}"(.*?)\n  [A-Z]', self.texto, re.S)
                self.assertIsNotNone(bloco, f"{funcao}-{tipo}")
                self.assertIn(f"Period: {periodo}", bloco.group(1))
                self.assertIn("AlarmActions", bloco.group(1))

    def test_o_email_nao_tem_valor_padrao_no_repositorio(self):
        parametro = re.search(r"\n  EmailDeAviso:\n(.*?)\n\n", self.texto, re.S).group(1)
        self.assertNotIn("Default:", parametro)


if __name__ == "__main__":
    unittest.main()
