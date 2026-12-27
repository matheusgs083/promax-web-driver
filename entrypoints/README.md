# Entry Points

Esta pasta concentra a implementacao real dos fluxos executaveis do projeto.

Referencias relacionadas:

- [../core/README.md](../core/README.md): organizacao dos componentes de infraestrutura
- [../pages/README.md](../pages/README.md): organizacao dos page objects
- [../docs/README.md](../docs/README.md): contexto tecnico e historico do projeto

Mapeamento atual:

- `reports/`
  - fluxos de relatorios, fechamento, repescagem e o legado `140510`
- `processes/`
  - fluxos transacionais, como pedidos e lote de condicao
- `maintenance/`
  - operacoes de suporte, como reprocessamento de publicacao
- `tools/`
  - utilitarios operacionais, como o mapeador

Sem comando no `cli.py`, rode direto pelo modulo (`python -m entrypoints.reports.relatorio_140510`):

- `reports/relatorio_030312.py`, `reports/relatorio_140510.py`
- `processes/mapa_030330.py`, `processes/extrair_logs_lote.py`

