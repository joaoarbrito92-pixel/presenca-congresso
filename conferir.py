"""python3 conferir.py anterior.js novo.js: falha se o painel novo perdeu dias ou ficou incompleto."""
import json
import sys


def ler(caminho):
    with open(caminho, encoding="utf-8") as f:
        return json.loads(f.read().strip()[len("window.DADOS="):-1])["casas"]


antes, depois = ler(sys.argv[1]), ler(sys.argv[2])
erros = []
for casa in ("camara", "senado"):
    a, d = antes[casa], depois[casa]
    print(f"{casa}: {len(a['dias'])} -> {len(d['dias'])} dias")
    if not d["dias"] or set(a["dias"]) - set(d["dias"]):
        erros.append(f"{casa}: dias sumiram {sorted(set(a['dias']) - set(d['dias']))[:5]}")
    if d["falhas"]:
        erros.append(f"{casa}: consultas com falha {d['falhas'][:5]}")
sys.exit("\n".join(erros) or 0)
