# Presença no Congresso

Painel de presença e faltas de deputados federais e senadores, com dados oficiais.

1. Instale o Python 3.9 ou mais novo (não precisa de nenhum pacote).
2. Nesta pasta, rode `python3 coletar.py` (no Windows, `python coletar.py`). A primeira vez faz uma consulta por dia de sessão e leva uns 15 a 30 minutos; as próximas só buscam o que falta e revisam os últimos 45 dias.
3. Abra `painel/index.html` no navegador.

Período maior: `python3 coletar.py --desde 2019-02-01`. Testes: `python3 testes.py`.

| Casa | Fonte | O que conta |
|---|---|---|
| Câmara | `SitCamaraWS/ListarPresencasDia` | Frequência diária em plenário, com motivo |
| Senado | `dadosabertos/votacao` | Participação em votações nominais, por dia |

Limites: comissões, deputados estaduais, distritais e vereadores não entram. Deputados que mudam de nome parlamentar são unidos pelo número da carteira.

## Site

`.github/workflows/atualizar.yml` publica a pasta `painel` no GitHub Pages a cada envio para a `main`. Em *Settings > Pages*, a fonte precisa ser **GitHub Actions**.

A coleta não roda no GitHub, porque o site da Câmara não responde aos servidores dele. Para atualizar o site, em outro computador:

1. `cp painel/dados.js /tmp/anterior.js`
2. `python3 coletar.py`
3. `python3 conferir.py /tmp/anterior.js painel/dados.js` (acusa dias que sumiram ou consultas que falharam)
4. Envie `painel/dados.js` para a `main`.
