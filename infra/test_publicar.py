"""Testa o publicador da instancia publica (infra/publicar.py).

Nada aqui fala com a AWS: o "executar" e trocado por um que so anota o comando
pedido e devolve o que o comando de verdade devolveria.
"""
import contextlib
import datetime
import io
import pathlib
import tempfile
import unittest

import publicar

CONTA = "123456789012"   # falso, so com a forma de um numero de conta
# Enderecos de exemplo (so "x"): o verificador de vazamento os aceita justamente
# por nao apontarem para nada.
API = "https://xxxx.lambda-url.us-east-1.on.aws/"
PAGINA = "https://xxxxx.lambda-url.us-east-1.on.aws/"


class ExecutorFalso:
    def __init__(self, pela_metade=None, falha_no_deploy=False, motivo=""):
        self.comandos = []
        self.pela_metade = pela_metade       # nome de uma pilha em ROLLBACK_COMPLETE
        self.falha_no_deploy = falha_no_deploy
        self.motivo = motivo

    def __call__(self, comando, cwd=None):
        self.comandos.append(comando)
        if comando[:3] == ["aws", "cloudformation", "list-stacks"]:
            return (self.pela_metade or "") + "\n"
        if comando[:3] == ["aws", "cloudformation", "describe-stack-events"]:
            return self.motivo + "\n"
        if comando[:3] == ["aws", "cloudformation", "deploy"] and self.falha_no_deploy:
            raise SystemExit("falhou: aws cloudformation deploy ...")
        if comando[:3] == ["aws", "sts", "get-caller-identity"]:
            return CONTA + "\n"
        if comando[:3] == ["aws", "cloudformation", "describe-stacks"]:
            pilha = comando[comando.index("--stack-name") + 1]
            return (API if pilha == publicar.PILHA_API else PAGINA) + "\n"
        return ""

    def com(self, *inicio):
        return [c for c in self.comandos if c[:len(inicio)] == list(inicio)]


class PublicarPaginaTest(unittest.TestCase):
    def publicar(self, baixar, agora=datetime.datetime(2026, 11, 11, 21, 5, 9)):
        self.executar = ExecutorFalso()
        with tempfile.TemporaryDirectory() as pasta:
            montado = pathlib.Path(pasta) / "painel.js"
            montado.write_text("codigo novo", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                return publicar.publicar_pagina(
                    self.executar, baixar, agora, esperar=lambda s: None, maven=["mvn-falso"],
                    preparar=lambda api: None, montado=montado)

    def test_a_chave_do_codigo_e_o_nome_do_arquivo_enviado(self):
        self.publicar(lambda url: "codigo novo")
        (envio,) = self.executar.com("aws", "s3", "cp")
        destino = envio[envio.index("--region") - 1]
        (deploy,) = self.executar.com("aws", "cloudformation", "deploy")
        self.assertTrue(destino.endswith("/pagina/sentinela-pagina-20261111-210509.jar"))
        self.assertIn("ChaveDoCodigo=pagina/sentinela-pagina-20261111-210509.jar", deploy)
        self.assertIn(f"BucketDoCodigo={publicar.nome_do_bucket(CONTA)}", deploy)

    def test_cada_publicacao_tem_nome_novo_senao_a_aws_nao_atualiza(self):
        antes = publicar.chave_do_jar(datetime.datetime(2026, 11, 11, 21, 5, 9))
        depois = publicar.chave_do_jar(datetime.datetime(2026, 11, 11, 21, 5, 10))
        self.assertNotEqual(antes, depois)

    def test_so_toca_na_instancia_publica(self):
        self.publicar(lambda url: "codigo novo")
        texto = " ".join(" ".join(c) for c in self.executar.comandos)
        self.assertNotIn("privado", texto)
        self.assertIn("Ambiente=publico", texto)

    def test_quebra_de_linha_do_windows_nao_conta_como_diferenca(self):
        # Caso real: o arquivo montado no Windows tem CRLF, e o texto lido dele,
        # LF. A primeira versao desta conferencia reprovou uma pagina correta.
        self.executar = ExecutorFalso()
        with tempfile.TemporaryDirectory() as pasta:
            montado = pathlib.Path(pasta) / "painel.js"
            montado.write_bytes(b"linha 1\r\nlinha 2\r\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertTrue(publicar.conferir_no_ar(
                    self.executar, lambda url: "linha 1\r\nlinha 2\r\n", lambda s: None, montado))

    def test_falha_se_a_pagina_no_ar_nao_for_a_nova(self):
        with self.assertRaises(SystemExit):
            self.publicar(lambda url: "codigo antigo")

    def test_nao_ha_chave_nem_segredo_nos_comandos(self):
        self.publicar(lambda url: "codigo novo")
        texto = " ".join(" ".join(c) for c in self.executar.comandos).lower()
        for proibido in ("chaveleitura", "chavedeleitura", "x-chave", "password", "secret"):
            self.assertNotIn(proibido, texto)


class DisjuntorTest(unittest.TestCase):
    def test_sem_email_nao_publica_nada(self):
        executar = ExecutorFalso()
        for ruim in ("", "sem-arroba", None):
            with self.assertRaises(SystemExit):
                publicar.publicar_disjuntor(executar, ruim)
        self.assertEqual(executar.comandos, [])

    def test_publica_a_pilha_do_disjuntor_com_o_email(self):
        executar = ExecutorFalso()
        with contextlib.redirect_stdout(io.StringIO()):
            publicar.publicar_disjuntor(executar, "alguem@exemplo.com")
        (deploy,) = executar.com("aws", "cloudformation", "deploy")
        self.assertIn(publicar.PILHA_DISJUNTOR, deploy)
        self.assertIn("EmailDeAviso=alguem@exemplo.com", deploy)


class DemoTest(unittest.TestCase):
    def test_a_api_e_o_publicador_recebem_a_mesma_chave_e_ela_nao_e_mostrada(self):
        executar = ExecutorFalso()
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            publicar.publicar_demo(executar, sortear=lambda: "chave-sorteada-de-teste")
        api, demo = executar.com("aws", "cloudformation", "deploy")
        for comando in (api, demo):
            self.assertIn("ChaveDaDemonstracao=chave-sorteada-de-teste", comando)
        self.assertIn(publicar.PILHA_API, api)
        self.assertIn(publicar.PILHA_DEMO, demo)
        self.assertNotIn("chave-sorteada-de-teste", saida.getvalue())


class ImplantarTest(unittest.TestCase):
    COMANDO = ["aws", "cloudformation", "deploy", "--stack-name", "pilha-x"]

    def test_remove_antes_a_pilha_que_ficou_pela_metade(self):
        executar = ExecutorFalso(pela_metade="pilha-x")
        with contextlib.redirect_stdout(io.StringIO()):
            publicar.implantar(executar, "pilha-x", self.COMANDO)
        verbos = [c[2] for c in executar.comandos if c[1] == "cloudformation"]
        self.assertEqual(verbos, ["list-stacks", "delete-stack", "wait", "deploy"])

    def test_pilha_em_estado_normal_nao_e_removida(self):
        executar = ExecutorFalso()
        publicar.implantar(executar, "pilha-x", self.COMANDO)
        self.assertEqual(executar.com("aws", "cloudformation", "delete-stack"), [])
        self.assertEqual(len(executar.com("aws", "cloudformation", "deploy")), 1)

    def test_se_falhar_mostra_o_motivo_sem_numero_de_conta_e_segue_falhando(self):
        executar = ExecutorFalso(falha_no_deploy=True,
                                 motivo=f"User: arn:aws:iam::{CONTA}:user/x nao tem permissao")
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida), self.assertRaises(SystemExit):
            publicar.implantar(executar, "pilha-x", self.COMANDO)
        self.assertIn("nao tem permissao", saida.getvalue())
        self.assertNotIn(CONTA, saida.getvalue())


class LimparTest(unittest.TestCase):
    def test_esconde_conta_e_endereco_de_lambda(self):
        texto = f"User: arn:aws:iam::{CONTA}:user/x em {API}"
        limpo = publicar.limpar(texto)
        self.assertNotIn(CONTA, limpo)
        self.assertNotIn("lambda-url", limpo)


if __name__ == "__main__":
    unittest.main()
