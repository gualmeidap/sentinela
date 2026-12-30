"""Testa o publicador de eventos de exemplo. Nada aqui fala com a rede."""
import contextlib
import datetime
import io
import json
import pathlib
import random
import re
import sys
import unittest
import urllib.error

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent / "demo"))
import publicador_demo as demo  # noqa: E402

AGORA = datetime.datetime(2026, 12, 29, 12, 0, tzinfo=datetime.timezone.utc)
API = "https://xxxx.lambda-url.us-east-1.on.aws/"
CHAVE = "chave-so-de-teste"


class ApiFalsa:
    def __init__(self, erro=None):
        self.pedidos = []
        self.erro = erro

    def __call__(self, requisicao, timeout):
        self.pedidos.append(requisicao)
        if self.erro:
            raise self.erro
        return contextlib.nullcontext()


def publicar(api, semente=1):
    saida = io.StringIO()
    with contextlib.redirect_stdout(saida):
        aceitos = demo.publicar(API, CHAVE, random.Random(semente), AGORA, abrir=api)
    return aceitos, saida.getvalue()


class PublicadorDemoTest(unittest.TestCase):
    def test_envia_de_um_a_tres_eventos_com_a_chave_no_cabecalho(self):
        for semente in range(20):
            api = ApiFalsa()
            aceitos, _ = publicar(api, semente)
            self.assertIn(aceitos, (1, 2, 3))
            self.assertEqual(len(api.pedidos), aceitos)
        pedido = api.pedidos[0]
        self.assertEqual(pedido.full_url, API + "eventos")
        self.assertEqual(pedido.get_header("X-chave-aplicacao"), CHAVE)
        self.assertEqual(json.loads(pedido.data)["ocorridoEm"], "2026-12-29T12:00:00Z")

    def test_motivo_so_existe_em_falha(self):
        sorteio = random.Random(7)
        eventos = [demo.gerar_evento(sorteio, AGORA) for _ in range(500)]
        self.assertEqual({e["resultado"] for e in eventos}, {"sucesso", "falha"})
        for evento in eventos:
            self.assertEqual("motivo" in evento, evento["resultado"] == "falha")

    def test_os_codigos_estao_na_lista_fechada_da_api(self):
        raiz = pathlib.Path(__file__).resolve().parent.parent
        texto = (raiz / "api/src/main/resources/application.yml").read_text(encoding="utf-8")
        cadastrados = set(re.findall(r"^\s+- ([a-z0-9_.-]+)\s*$", texto, re.MULTILINE))
        usados = {*demo.TIPOS, *demo.MOTIVOS, "campus", "canal"}
        self.assertEqual(usados - cadastrados, set())

    def test_recusa_da_api_para_a_rodada_sem_mostrar_a_chave(self):
        api = ApiFalsa(urllib.error.HTTPError(API, 401, "nao", {}, None))
        aceitos, saida = publicar(api)
        self.assertEqual((aceitos, len(api.pedidos)), (0, 1))
        self.assertIn("401", saida)
        self.assertNotIn(CHAVE, saida)

    def test_api_sem_resposta_nao_vaza_excecao(self):
        aceitos, saida = publicar(ApiFalsa(TimeoutError()))
        self.assertEqual(aceitos, 0)
        self.assertIn("TimeoutError", saida)


if __name__ == "__main__":
    unittest.main()
