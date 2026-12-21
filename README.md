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

## Site automático

`.github/workflows/atualizar.yml` coleta os dados de terça a sábado, às 5h17 de Brasília, e publica a pasta `painel` no GitHub Pages. Em *Settings > Pages*, a fonte precisa ser **GitHub Actions**. Se a coleta falhar ou algum dia sumir, o site anterior continua no ar.
