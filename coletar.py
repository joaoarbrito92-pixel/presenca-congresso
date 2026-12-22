#!/usr/bin/env python3
"""Baixa a presença oficial de deputados federais e senadores e atualiza o painel.

    python3 coletar.py                       # desde 01/02/2023 (legislatura atual)
    python3 coletar.py --desde 2019-02-01    # período maior
    python3 coletar.py --so-painel           # só refaz o painel, sem baixar

Só usa a biblioteca padrão. Pode ser repetido: dias já baixados são pulados,
menos os últimos 45, porque justificativas costumam ser lançadas depois.
"""
import argparse
import csv
import datetime as dt
import http.client
import json
import sqlite3
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
BANCO = RAIZ / "presenca.db"
SAIDA = RAIZ / "painel" / "dados.js"
CAMARA = "https://www.camara.leg.br/SitCamaraWS/SessoesReunioes.asmx/ListarPresencasDia"
EVENTOS = "https://dadosabertos.camara.leg.br/arquivos/eventos/csv/eventos-{}.csv"
SENADO = "https://legis.senado.leg.br/dadosabertos/votacao"
REVISAR_DIAS = 45

# P = presente, J = ausência justificada ou licença, F = falta sem justificativa,
# X = código desconhecido (fica fora da conta e é avisado).
# "Presença (~)": a Câmara dá presença no dia apesar de ausência na sessão; seguimos o rótulo do dia.
FREQ_CAMARA = {"presença": "P", "presença (~)": "P", "ausência justificada": "J", "ausência": "F"}
VOTO_PRESENTE = {"sim", "não", "nao", "abstenção", "votou", "p-nrv", "p-od", "obstrução"}
VOTO_JUSTIFICADO = {
    "ap": "Atividade parlamentar", "mis": "Missão", "ls": "Licença saúde",
    "lp": "Licença particular", "lg": "Licença gestante", "lap": "Licença adoção/paternidade",
    "merc": "Representação no Mercosul",
}
VOTO_FALTA = {"ncom"}
# A Câmara corta a sigla em 10 letras.
PARTIDOS = {"republican": "REPUBLICANOS", "solidaried": "SOLIDARIEDADE",
            "missão": "Missão", "s.part.": "Sem partido"}

ESQUEMA = """
CREATE TABLE IF NOT EXISTS presenca (
  casa TEXT, data TEXT, chave TEXT, nome TEXT, partido TEXT, uf TEXT,
  situacao TEXT, motivo TEXT, carteira TEXT, PRIMARY KEY (casa, data, chave));
CREATE TABLE IF NOT EXISTS coleta (
  casa TEXT, periodo TEXT, ok INTEGER, erro TEXT, em TEXT, PRIMARY KEY (casa, periodo));
"""


def limpo(texto):
    return " ".join((texto or "").split())


def partido(texto):
    return PARTIDOS.get(limpo(texto).lower(), limpo(texto))


def normal(texto):
    s = unicodedata.normalize("NFKD", limpo(texto)).encode("ascii", "ignore").decode()
    return s.lower()


def baixar(url, params, tentativas=4):
    pedido = urllib.request.Request(
        url + "?" + urllib.parse.urlencode(params),
        headers={"User-Agent": "painel-presenca/1.0", "Accept": "application/json, text/xml, */*"})
    for n in range(tentativas):
        try:
            with urllib.request.urlopen(pedido, timeout=90) as r:
                return r.read()
        except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException) as erro:
            codigo = getattr(erro, "code", None)
            if n == tentativas - 1 or (codigo and codigo < 500 and codigo != 429):
                raise
            time.sleep(2 ** (n + 1))


def ler_camara(xml, data):
    """XML de um dia -> linhas. Dia sem sessão devolve lista vazia."""
    linhas = []
    raiz = ET.fromstring(xml)
    legislatura = limpo(raiz.findtext("legislatura"))
    for p in raiz.iter("parlamentar"):
        nome = limpo(p.findtext("nomeParlamentar")).rsplit("-", 1)[0].strip()
        uf = limpo(p.findtext("siglaUF")).upper()
        freq = limpo(p.findtext("descricaoFrequenciaDia"))
        sit = FREQ_CAMARA.get(freq.lower(), "X")
        motivo = limpo(p.findtext("justificativa")) if sit != "P" else ""
        if sit == "X":
            motivo = f"Código não reconhecido: {freq or 'vazio'}"
        linhas.append(("camara", data, f"{normal(nome)}|{uf}", nome,
                       partido(p.findtext("siglaPartido")), uf, sit, motivo,
                       f"{legislatura}:{limpo(p.findtext('carteiraParlamentar'))}"))
    return linhas


def classificar_voto(sigla, descricao=""):
    s = limpo(sigla).lower()
    if s in VOTO_PRESENTE or s.startswith("presidente"):
        return "P", ""
    if s in VOTO_JUSTIFICADO:
        return "J", limpo(descricao) or VOTO_JUSTIFICADO[s]
    if s in VOTO_FALTA:
        return "F", ""
    return "X", f"Código não reconhecido: {sigla or 'vazio'} {limpo(descricao)}".strip()


def ler_senado(votacoes):
    """Votações -> uma linha por senador e dia. Participar de uma votação já é presença."""
    ordem = {"P": 0, "J": 1, "F": 2, "X": 3}
    dias = {}
    for v in votacoes or []:
        if v.get("casaSessao", "SF") != "SF":
            continue  # sessão conjunta do Congresso não é plenário do Senado
        data = (v.get("dataSessao") or "")[:10]
        for voto in v.get("votos") or []:
            sit, motivo = classificar_voto(voto.get("siglaVotoParlamentar"),
                                           voto.get("descricaoVotoParlamentar"))
            chave = str(voto.get("codigoParlamentar"))
            atual = dias.get((data, chave))
            if atual is None or ordem[sit] < ordem[atual[6]]:
                dias[data, chave] = ("senado", data, chave, limpo(voto.get("nomeParlamentar")),
                                     partido(voto.get("siglaPartidoParlamentar")),
                                     limpo(voto.get("siglaUFParlamentar")), sit, motivo, "")
    return list(dias.values())


def dias_de_sessao(texto_csv):
    """Dias com sessão deliberativa ou preparatória, no arquivo anual de eventos."""
    return {r["dataHoraInicio"][:10] for r in csv.DictReader(texto_csv.splitlines(), delimiter=";")
            if (r["descricaoTipo"] or "").startswith(("Sessão Deliberativa", "Sessão Preparatória"))}


def filtrar_dias(dias):
    """O serviço de presença é lento: consulta só dias com sessão. Sem o arquivo, consulta todos."""
    com_sessao, sem_arquivo = set(), set()
    for ano in sorted({d.year for d in dias}):
        try:
            achados = dias_de_sessao(baixar(EVENTOS.format(ano), {}).decode("utf-8-sig"))
        except Exception as erro:
            achados = set()
            print(f"  eventos de {ano} indisponíveis ({erro})")
        if achados:
            com_sessao |= achados
        else:
            sem_arquivo.add(ano)
    return [d for d in dias if d.year in sem_arquivo or d.isoformat() in com_sessao]


def baixar_dia_camara(dia):
    xml = baixar(CAMARA, {"data": dia.strftime("%d/%m/%Y"), "numLegislatura": "",
                          "numMatriculaParlamentar": "", "siglaPartido": "", "siglaUF": ""})
    return ler_camara(xml, dia.isoformat())


def baixar_mes_senado(inicio):
    fim = (inicio.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)
    bruto = baixar(SENADO, {"dataInicio": inicio.isoformat(), "dataFim": fim.isoformat()})
    return ler_senado(json.loads(bruto) if bruto.strip() else [])


def coletar(con, casa, itens, rotulo, funcao, recente):
    """Baixa cada item (dia ou mês); cada um é gravado por inteiro ou não é gravado."""
    feitos = {r[0] for r in con.execute("SELECT periodo FROM coleta WHERE casa=? AND ok=1", (casa,))}
    fila = [i for i in itens if rotulo(i) not in feitos or recente(i)]
    print(f"{casa}: {len(fila)} consultas ({len(itens) - len(fila)} já feitas)", flush=True)

    def tarefa(item):
        try:
            return item, funcao(item), None
        except Exception as erro:  # registrado no banco e mostrado no painel
            return item, None, f"{type(erro).__name__}: {erro}"

    falhas = 0
    with ThreadPoolExecutor(6) as ex:
        for n, (item, linhas, erro) in enumerate(ex.map(tarefa, fila), 1):
            per, agora = rotulo(item), dt.datetime.now().isoformat(timespec="seconds")
            with con:
                if erro:
                    falhas += 1
                    print(f"  falhou {per}: {erro}", flush=True)
                    con.execute("INSERT INTO coleta VALUES (?,?,0,?,?) ON CONFLICT DO UPDATE "
                                "SET erro=excluded.erro, em=excluded.em", (casa, per, erro, agora))
                else:
                    con.execute("DELETE FROM presenca WHERE casa=? AND data LIKE ?", (casa, per + "%"))
                    con.executemany("INSERT OR REPLACE INTO presenca VALUES (?,?,?,?,?,?,?,?,?)", linhas)
                    con.execute("INSERT OR REPLACE INTO coleta VALUES (?,?,1,NULL,?)", (casa, per, agora))
            if n % 50 == 0:
                print(f"  {n}/{len(fila)}", flush=True)
    return falhas


def unir_nomes(con, casa):
    """chave -> chave única da pessoa. Quem mudou de nome mantém a carteira na legislatura."""
    pai = {}

    def raiz(x):
        while pai.setdefault(x, x) != x:
            x = pai[x]
        return x
    for chave, carteira in con.execute(
            "SELECT DISTINCT chave, carteira FROM presenca WHERE casa=? AND carteira<>''", (casa,)):
        pai[raiz("c" + carteira)] = raiz(chave)
    return lambda chave: raiz(chave)


def gerar(con):
    """Banco -> painel/dados.js: uma letra por pessoa e dia, na ordem de `dias`."""
    casas = {}
    for casa in ("camara", "senado"):
        dias = [r[0] for r in con.execute(
            "SELECT DISTINCT data FROM presenca WHERE casa=? ORDER BY data", (casa,))]
        pos = {d: i for i, d in enumerate(dias)}
        motivos, pessoas, pessoa = {}, {}, unir_nomes(con, casa)
        for data, chave, nome, sigla, uf, sit, motivo in con.execute(
                "SELECT data,chave,nome,partido,uf,situacao,motivo FROM presenca "
                "WHERE casa=? ORDER BY data", (casa,)):
            p = pessoas.setdefault(pessoa(chave), {"s": ["-"] * len(dias), "m": {}, "h": []})
            p.update(n=nome, p=sigla or "Sem partido", u=uf)  # vale o registro mais recente
            p["s"][pos[data]] = sit
            if not p["h"] or p["h"][-1][1] != p["p"]:
                p["h"].append([pos[data], p["p"]])  # a partir deste dia, neste partido
            if motivo:
                p["m"][pos[data]] = motivos.setdefault(motivo, len(motivos))
        for p in pessoas.values():
            p["s"] = "".join(p["s"])
            if len(p["h"]) == 1:
                del p["h"]  # nunca trocou de partido
        casas[casa] = {
            "dias": dias, "motivos": list(motivos),
            "pessoas": sorted(pessoas.values(), key=lambda p: normal(p["n"])),
            "falhas": [r[0] for r in con.execute(
                "SELECT periodo FROM coleta WHERE casa=? AND ok=0 ORDER BY periodo", (casa,))]}
    dados = {"geradoEm": dt.date.today().isoformat(), "casas": casas}
    texto = json.dumps(dados, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    SAIDA.parent.mkdir(exist_ok=True)
    SAIDA.write_text("window.DADOS=" + texto + ";\n", encoding="utf-8")
    for casa, c in casas.items():
        print(f"{casa}: {len(c['pessoas'])} parlamentares, {len(c['dias'])} dias com registro")
    for casa, motivo, n in con.execute("SELECT casa,motivo,count(*) FROM presenca "
                                       "WHERE situacao='X' GROUP BY 1,2"):
        print(f"ATENÇÃO {casa}: {n}x {motivo} (fora da conta)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--desde", type=dt.date.fromisoformat, default=dt.date(2023, 2, 1),
                    help="AAAA-MM-DD")
    ap.add_argument("--ate", type=dt.date.fromisoformat, default=dt.date.today())
    ap.add_argument("--casa", choices=["camara", "senado", "todas"], default="todas")
    ap.add_argument("--so-painel", action="store_true")
    a = ap.parse_args()
    if a.desde > a.ate:
        ap.error("--desde precisa ser antes de --ate")
    con = sqlite3.connect(BANCO, timeout=60)
    con.executescript(ESQUEMA)
    falhas = 0
    if not a.so_painel:
        limite = dt.date.today() - dt.timedelta(days=REVISAR_DIAS)
        dias = [a.desde + dt.timedelta(days=i) for i in range((a.ate - a.desde).days + 1)]
        if a.casa != "senado":
            falhas += coletar(con, "camara", filtrar_dias(dias), dt.date.isoformat, baixar_dia_camara,
                              lambda d: d >= limite)
        if a.casa != "camara":
            meses = sorted({d.replace(day=1) for d in dias})
            falhas += coletar(con, "senado", meses, lambda d: d.strftime("%Y-%m"), baixar_mes_senado,
                              lambda d: d >= limite.replace(day=1))
    gerar(con)
    if falhas:
        raise SystemExit(f"{falhas} consultas falharam. Rode de novo para tentar só o que faltou.")


if __name__ == "__main__":
    main()
