"""Testa o alarme de aviso da instancia privada (infra/alarmes-privado.yaml).

Garante a regra que mais importa aqui: o alarme da privada so avisa. Ligar uma
acao de desligar nele derrubaria a API que recebe os eventos reais.
"""
import pathlib
import re
import unittest

TEMPLATE = pathlib.Path(__file__).resolve().parent / "alarmes-privado.yaml"


class AlarmesPrivadoTest(unittest.TestCase):
    def setUp(self):
        self.texto = TEMPLATE.read_text(encoding="utf-8")

    def test_nenhum_alarme_tem_acao_de_desligar(self):
        self.assertNotIn("AWS::Lambda::Function", self.texto)
        self.assertNotIn("PutFunctionConcurrency", self.texto)
        acoes = re.findall(r"AlarmActions:\n\s+- !Ref (\w+)", self.texto)
        self.assertEqual(set(acoes), {"TopicoDeAvisos"})

    def test_os_dois_alarmes_olham_a_api_privada(self):
        alvos = re.findall(r'Value: !Sub "sentinela-\$\{Ambiente\}-api"', self.texto)
        self.assertEqual(len(alvos), 2)

    def test_periodos_de_rajada_e_de_hora(self):
        self.assertRegex(self.texto, r"AlarmeApiRajada:[\s\S]*?Period: 300")
        self.assertRegex(self.texto, r"AlarmeApiSustentado:[\s\S]*?Period: 3600")

    def test_o_email_nao_tem_valor_padrao_no_repositorio(self):
        bloco = re.search(r"\n  EmailDeAviso:\n([\s\S]*?)\n\n", self.texto).group(1)
        self.assertNotIn("Default:", bloco)

    def test_o_limite_da_privada_e_acima_do_uso_normal(self):
        # o Mantis faz ~25 por hora; o limite por hora precisa ficar bem acima disso
        limite = int(re.search(r"LimiteDaApiPorHora:\n\s+Type: Number\n\s+Default: (\d+)", self.texto).group(1))
        self.assertGreater(limite, 25 * 10)


if __name__ == "__main__":
    unittest.main()
