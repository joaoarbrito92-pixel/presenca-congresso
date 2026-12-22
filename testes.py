"""python3 testes.py  (roda sem internet)"""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

import coletar as c


def dep(nome, uf, freq, just="", cart="1"):
    return (f"<parlamentar><carteiraParlamentar>{cart}</carteiraParlamentar><nomeParlamentar>{nome}-PX/{uf}</nomeParlamentar><siglaPartido>PX</siglaPartido>"
            f"<siglaUF>{uf}</siglaUF><descricaoFrequenciaDia>{freq}</descricaoFrequenciaDia>"
            f"<justificativa>\n {just}</justificativa></parlamentar>")


def voto(cod, sigla):
    return {"codigoParlamentar": cod, "nomeParlamentar": f"S{cod}", "siglaPartidoParlamentar": "PX",
            "siglaUFParlamentar": "AC", "siglaVotoParlamentar": sigla}


class Testes(unittest.TestCase):
    def test_camara(self):
        xml = ("<dia><parlamentares>" + dep("Ana-Lia", "SP", "Presença") +
               dep("Bia", "RJ", "Ausência justificada", "Missão") + dep("Caio", "AC", "Ausência") +
               dep("Duda", "AC", "Outra") + "</parlamentares></dia>")
        r = c.ler_camara(xml, "2025-03-11")
        self.assertEqual([(x[3], x[6]) for x in r], [("Ana-Lia", "P"), ("Bia", "J"), ("Caio", "F"), ("Duda", "X")])
        self.assertEqual(r[1][7], "Missão")
        self.assertEqual(c.ler_camara("<dia />", "2025-03-09"), [])

    def test_senado_uma_votacao_basta(self):
        v = [{"dataSessao": "2025-03-11", "votos": [voto(1, "NCom"), voto(2, "NCom"), voto(3, "MIS")]},
             {"dataSessao": "2025-03-11", "votos": [voto(1, "Sim"), voto(2, "NCom"), voto(3, "NCom")]}]
        self.assertEqual({x[2]: x[6] for x in c.ler_senado(v)}, {"1": "P", "2": "F", "3": "J"})

    def test_dias_de_sessao(self):
        t = ('"id";"dataHoraInicio";"descricaoTipo"\n"1";"2025-03-11T11:55";"Sessão Deliberativa"\n'
             '"2";"2025-03-12T09:00";"Seminário"')
        self.assertEqual(c.dias_de_sessao(t), {"2025-03-11"})

    def test_votos(self):
        for s, e in [("Votou", "P"), ("Presidente (art. 51 RISF)", "P"), ("P-NRV", "P"), ("LS", "J"), ("ZZZ", "X")]:
            self.assertEqual(c.classificar_voto(s)[0], e)

    def test_mudou_de_nome(self):
        with tempfile.TemporaryDirectory() as t:
            c.SAIDA = Path(t) / "dados.js"
            con = sqlite3.connect(":memory:")
            con.executescript(c.ESQUEMA)
            for dia, nome in [("2025-03-11", "Cel Zé"), ("2025-03-12", "Zé")]:
                xml = ("<dia><legislatura>57</legislatura>" + dep(nome, "SP", "Presença", cart="7") +
                       dep("Outro", "SP", "Presença (~)", cart="8") + "</dia>")
                con.executemany("INSERT INTO presenca VALUES (?,?,?,?,?,?,?,?,?)", c.ler_camara(xml, dia))
            c.gerar(con)
            d = json.loads(c.SAIDA.read_text()[13:-2])["casas"]["camara"]["pessoas"]
            self.assertEqual([(p["n"], p["s"]) for p in d], [("Outro", "PP"), ("Zé", "PP")])

    def test_troca_de_partido(self):
        with tempfile.TemporaryDirectory() as t:
            c.SAIDA = Path(t) / "dados.js"
            con = sqlite3.connect(":memory:")
            con.executescript(c.ESQUEMA)
            for dia, sigla in [("2025-03-11", "PA"), ("2025-03-12", "PB"), ("2025-03-13", "PB")]:
                con.execute("INSERT INTO presenca VALUES ('camara',?,'ana|SP','Ana',?,'SP','P','','57:1')", (dia, sigla))
            c.gerar(con)
            p = json.loads(c.SAIDA.read_text()[13:-2])["casas"]["camara"]["pessoas"][0]
            self.assertEqual((p["p"], p["h"]), ("PB", [[0, "PA"], [1, "PB"]]))

    def test_coleta_falha_e_repete(self):
        with tempfile.TemporaryDirectory() as t:
            c.SAIDA = Path(t) / "dados.js"
            con = sqlite3.connect(":memory:")
            con.executescript(c.ESQUEMA)

            def boa(d):
                return c.ler_camara("<dia>" + dep("Ana", "SP", "Presença") + "</dia>", d)

            def ruim(d):
                if d == "2025-03-12":
                    raise OSError("rede")
                return boa(d)
            itens = ["2025-03-11", "2025-03-12"]
            args = (con, "camara", itens, str)
            self.assertEqual(c.coletar(*args, ruim, lambda d: False), 1)
            c.gerar(con)
            d = json.loads(c.SAIDA.read_text()[13:-2])["casas"]["camara"]
            self.assertEqual((d["falhas"], d["pessoas"][0]["s"]), (["2025-03-12"], "P"))
            self.assertEqual(c.coletar(*args, boa, lambda d: False), 0)
            c.gerar(con)
            d = json.loads(c.SAIDA.read_text()[13:-2])["casas"]["camara"]
            self.assertEqual((d["falhas"], d["pessoas"][0]["s"]), ([], "PP"))


unittest.main()
