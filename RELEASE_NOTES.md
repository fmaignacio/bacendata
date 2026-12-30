## v0.3.0 — Correção do catálogo

**Atualize se você usa séries pelo nome.** Até a v0.2.0, vários nomes devolviam outra série.

### Nomes que mudaram de série

| Nome | Antes | Agora |
|---|---|---|
| `reservas` | 7326 | 13982 (conceito liquidez) |
| `juros_pf` | 4189 (era Selic anualizada) | 20716 |
| `juros_credito` | 25434 (era taxa mensal de PJ) | 20717 |
| `inadimplencia_pj` | 21082 (era o total) | 21083 |
| `inadimplencia_pf` | 21112 (só recursos livres) | 21084 (total, comparável com PJ) |
| `selic_mensal` | 12 (era taxa diária) | 4390 |
| `selic_anual` | 4390 (era taxa mensal) | 4189 |

### Outras mudanças

- Removidos `focus_ipca` e `focus_selic`: o Focus não está no SGS.
- Rótulos corrigidos: `selic` é % ao dia; `dolar` e `euro` são cotação de venda.
- Novos nomes: `cdi`, `meta_selic`, `igpm`, `dolar_compra`.
- Respostas vazias (304) ou em HTML do BACEN agora geram nova tentativa.
- Consultas longas não devolvem mais histórico com buracos quando um trecho falha.
- `last` aceita mais de 20 valores.
- Datas em 29 de fevereiro e consultas de um só dia não falham mais.

---

## v0.2.0 — Primeira versão pública

Primeira release estável da biblioteca **bacendata** para acesso simplificado aos dados do Banco Central do Brasil via API SGS.

### Novidades

- **Consulta de séries temporais** — Use `sgs.get()` para buscar uma ou múltiplas séries do SGS com uma única chamada
- **Paginação automática** — Trata automaticamente a limitação de 10 anos por requisição imposta pelo Banco Central em março/2025, dividindo consultas longas em janelas menores
- **Requisições assíncronas** — Suporte a chamadas concorrentes para consultas com múltiplas séries ou períodos longos
- **Retries com backoff** — Resiliência contra falhas temporárias da API do BCB
- **Cache local** — Evita requisições repetidas para os mesmos dados
- **Catálogo de séries** — Consulte metadados das séries disponíveis no SGS
- **Exceções customizadas** — Erros claros e específicos: `SerieNaoEncontrada`, `BacenAPIError`, `BacenTimeoutError`, `ParametrosInvalidos`
- **Retorno em DataFrame** — Resultados prontos para análise com pandas

### Exemplo de uso

```python
from bacendata import sgs

# Série única
selic = sgs.get(11, start="2020-01-01")

# Múltiplas séries
df = sgs.get({"Selic": 11, "IPCA": 433}, start="2010-01-01")
```

### Requisitos

- Python >= 3.10
- httpx, pandas
