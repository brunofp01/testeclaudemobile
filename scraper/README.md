# Monitor QuintoAndar — Lourdes (BH)

`python3 scraper/quintoandar.py` lista os aluguéis ativos em Lourdes via API de busca do site (ordenada por mais recentes), compara com `scraper/seen.json` e imprime os novos. A 1ª execução só cria a base.
Para mudar de bairro, ajuste `BAIRRO` e `SLUG` no script.
