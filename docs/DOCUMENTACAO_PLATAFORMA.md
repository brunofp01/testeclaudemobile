# Documentação técnica — Monitor de imóveis QuintoAndar (Lourdes, Belo Horizonte)

Documento para revisão por desenvolvedor. Descreve o que foi construído, como cada parte funciona, quais APIs e sistemas são usados, as decisões de projeto, as limitações conhecidas e os riscos.

Data de referência: 04/12/2026. Repositório: `brunofp01/testeclaudemobile`, branch de trabalho `ccr-3f79ada7-7psm94`.

---

## 1. Objetivo

Descobrir automaticamente, todos os dias, os **imóveis novos publicados no QuintoAndar na região de Lourdes (Belo Horizonte/MG)** e enviar um relatório por e-mail ao proprietário. O foco atual é **venda**; o modo **aluguel** existe no código mas não está agendado.

Um segundo objetivo, ainda **não implementado**, é cruzar o catálogo da Privus Imóveis (privusimoveis.com.br) com o QuintoAndar para achar imóveis que ainda estão na Privus mas não estão mais ativos no QuintoAndar (ver seção 10).

---

## 2. Visão geral da arquitetura

Não há servidor próprio nem banco de dados. A "plataforma" é composta por:

| Peça | O que é |
|---|---|
| `scraper/quintoandar.py` | Script Python (somente biblioteca padrão) que consulta a API de busca do QuintoAndar, detecta imóveis novos e atualiza o estado. |
| `scraper/seen_venda.json` / `scraper/seen.json` | "Banco de dados" em arquivo JSON: IDs já vistos (venda / aluguel). Versionado no Git. |
| `scraper/status_codigos.py` | Utilitário que, dado um código do QuintoAndar, informa se o anúncio de venda e/ou aluguel está publicado. |
| Rotina agendada (Claude Code Remote) | Agendador em nuvem que dispara uma vez por dia um prompt para o agente (Claude), que executa o script, faz commit/push e envia o e-mail. |
| Ambiente de execução (Claude Code Remote) | Container Linux efêmero, com política de rede por lista de hosts permitidos. |
| Conector Gmail (MCP) | Usado pelo agente para enviar o e-mail do relatório. |
| GitHub | Persistência do estado (`seen_venda.json`) via commit/push na branch de trabalho. |

Fluxo diário:

```
Agendador (08:47 America/Sao_Paulo)
   └─> dispara prompt na sessão do agente
         1. git checkout + pull da branch
         2. python3 scraper/quintoandar.py venda
              ├─ POST na API de busca (paginado, ordenado por mais recentes)
              ├─ filtra por Lourdes
              ├─ compara com seen_venda.json  -> candidatos a "novos"
              ├─ para cada candidato: abre a página do anúncio e confere status "publicado"
              └─ atualiza seen_venda.json e imprime o relatório (Markdown)
         3. git commit + git push de seen_venda.json
         4. envia e-mail com o relatório (conector Gmail)
```

---

## 3. Ambiente e rede

O código roda em um container Linux gerenciado (Claude Code Remote), efêmero, com saída HTTPS por um proxy corporativo e **política de rede "limitada"**: só hosts explicitamente permitidos são acessíveis. Foi criado um ambiente pessoal chamado `testeclaudemobile` com os hosts liberados:

| Host | Para quê |
|---|---|
| `www.quintoandar.com.br` | Páginas dos anúncios (verificação de status) e página de busca (exploração inicial). |
| `apigw.prod.quintoandar.com.br` | API de busca de imóveis (fonte principal dos dados). |
| `www.privusimoveis.com.br`, `privusimoveis.com.br` | Liberados para a comparação com a Privus (ainda não usada em produção). |

Observações:
- Pacotes de gerenciadores (npm/PyPI) e hosts de servidores MCP também ficam acessíveis por configuração padrão.
- O `static.quintoandar.com.br` (bundles JS do site) **não** está liberado; o código não depende dele.
- O proxy injeta uma CA própria. O script usa `ssl.create_default_context(cafile=os.environ.get("SSL_CERT_FILE") or None)` para respeitar a variável `SSL_CERT_FILE` se existir; as variáveis `HTTPS_PROXY` do ambiente são honradas automaticamente pelo `urllib`.
- Fora desse container (máquina local, servidor próprio), os hosts acima precisam estar alcançáveis e o proxy/CA podem ser desnecessários.

---

## 4. Descoberta da API do QuintoAndar (como chegamos nela)

Esta seção importa para o revisor porque **a API usada não é documentada nem oficial**.

1. A página pública `https://www.quintoandar.com.br/alugar|comprar/imovel/lourdes-belo-horizonte-mg-brasil` é uma aplicação **Next.js** com renderização no servidor. O HTML traz um `<script id="__NEXT_DATA__">` com o estado inicial (Redux), incluindo `initialState.houses` com **apenas 24 imóveis**, em **ordem de relevância variável** a cada requisição, de um total declarado de ~651 (`search.visibleHouses.total`). Parâmetros de URL como `?pagina=2` ou `?ordenacao=...` são ignorados.
   - Teste de cobertura: 10 leituras da página (geral, `/apartamento`, `/casa`, `/kitnet`) acumularam só ~90 imóveis distintos. Inviável para detectar "novos".
2. O front-end carrega a lista completa de uma API de busca. Pelo formato e comportamento observados, o endpoint é:

   ```
   POST https://apigw.prod.quintoandar.com.br/house-listing-search/v2/search/list
   Content-Type: application/json
   ```

   O formato do corpo foi obtido por **tentativa e erro** (a API responde `400 "Invalid parameter type"` para corpo inválido). Pontos descobertos:
   - O campo `locationDescriptions: [{"description": "<slug>"}]` é **obrigatório**; sem ele a resposta é `4001 resource not found`.
   - `sorting.criteria` válido: `MOST_RECENT` (também `RELEVANCE`); `RECENCY`, `RECENT`, `PUBLICATION_DATE`, `LISTING_DATE` retornam 400.
   - `filters.businessContext`: `RENT` para aluguel e **`SALE` para venda** (`BUY` retorna 400).
   - Os nomes de campos aceitos em `fields` não são os mesmos para venda e aluguel (ex.: `rent`/`totalCost` só para aluguel; `salePrice` para venda). Pedir `rent`/`totalCost` em consulta de venda gera 400.
   - **Janela de paginação:** com `pageSize=100`, os offsets 0, 100, ..., 900 funcionam (1.000 resultados no total); o offset 1000 retorna HTTP 400 (testado até 2.100 resultados). Por isso o código limita a paginação a `JANELA = 1000`.
3. Para a verificação de status foi usada a página de detalhe do anúncio (`/imovel/<id>/comprar` ou `/alugar`), que também embute `__NEXT_DATA__` com `house.houseInfo.listings[]` e o campo `status`.

> **Risco:** é uma API interna sem contrato. Pode mudar de formato, exigir autenticação/token, aplicar rate limit ou bloquear o acesso automatizado. Os termos de uso do QuintoAndar não foram analisados; recomenda-se avaliação jurídica/de conformidade antes de uso comercial.

---

## 5. `scraper/quintoandar.py` — descrição detalhada

Somente biblioteca padrão do Python 3 (`json, os, re, ssl, sys, time, urllib, datetime`). Testado em Python 3.13.

### 5.1 Uso

```
python3 scraper/quintoandar.py            # padrão: venda
python3 scraper/quintoandar.py venda
python3 scraper/quintoandar.py aluguel
```

Saída: relatório em Markdown no `stdout`; mensagens de anúncios ignorados no `stderr`. Efeito colateral: reescreve o arquivo de estado do modo escolhido.

### 5.2 Constantes e configuração

| Constante | Valor | Significado |
|---|---|---|
| `API` | `https://apigw.prod.quintoandar.com.br/house-listing-search/v2/search/list` | Endpoint de busca. |
| `SLUG` | `lourdes-belo-horizonte-mg-brasil` | Identificador da localidade na API (mesmo slug das URLs do site). |
| `BAIRRO` | `Lourdes` | Nome usado no filtro de localização e no filtro pós-busca. |
| `PAGE` | `100` | Itens por requisição. |
| `JANELA` | `1000` | Teto de resultados paginados (limite da API). |
| `MODO` | `argv[1]` ou `venda` | Seleciona venda/aluguel. |
| `CONTEXTO` | `SALE` / `RENT` | `businessContext` da API. |
| `URL_BASE` | `comprar` / `alugar` | Parte da URL pública do anúncio. |
| `SEEN` | `seen_venda.json` (venda) / `seen.json` (aluguel) | Arquivo de estado. |
| `FIELDS` | `id,type,area,bedrooms,parkingSpaces,iptuPlusCondominium,address,neighbourhood,regionName,city` + (`salePrice` em venda; `rent,totalCost` em aluguel) | Campos solicitados à API. |

A latitude/longitude `-19.930935, -43.942724` (centro aproximado de Lourdes) está fixa no corpo da requisição.

### 5.3 `fetch(offset)`

Monta e envia o `POST` à API:

```json
{
  "context": {"mapShowing": false, "listShowing": true, "isSSR": false},
  "filters": {
    "businessContext": "SALE",
    "location": {
      "coordinate": {"lat": -19.930935, "lng": -43.942724},
      "neighborhood": "Lourdes", "city": "Belo Horizonte", "countryCode": "BR"
    }
  },
  "sorting": {"criteria": "MOST_RECENT", "order": "DESC"},
  "pagination": {"pageSize": 100, "offset": <offset>},
  "slug": "lourdes-belo-horizonte-mg-brasil",
  "fields": [ ... ],
  "locationDescriptions": [{"description": "lourdes-belo-horizonte-mg-brasil"}]
}
```

- Cabeçalhos: `Content-Type: application/json`, `User-Agent: Mozilla/5.0 Chrome/120`.
- Retry: até 3 tentativas com espera crescente (3 s, 6 s); na terceira falha propaga a exceção (o script termina com erro e traceback).
- Retorna o objeto `hits` da resposta: `hits.total.value` (total) e `hits.hits[]` (itens). Cada item tem `_id` e `_source` (campos pedidos), além de `orderedImageList`, `scoreMatchTag` etc. (ignorados).

Exemplo de `_source` (venda): `{"id": 895897153, "type": "Apartamento", "area": 56, "bedrooms": 1, "parkingSpaces": 1, "iptuPlusCondominium": 655, "salePrice": 710000, "address": "Rua Bernardo Guimarães", "city": "Belo Horizonte", "neighbourhood": "Funcionários", "regionName": "Savassi", ...}`

### 5.4 `listar()`

Pagina de 100 em 100 (`offset = 0, 100, ...`) até `min(total, JANELA)` ou até uma página vazia, deduplicando por ID (dicionário). Converte `_id` para `str` e injeta em `_source["id"]`. Retorna lista de imóveis **de toda a região retornada pela API** (a API devolve também bairros vizinhos).

Custo: para venda (total > 1000) são 10 requisições; para aluguel (~440) são 5.

### 5.5 `em_lourdes(s)`

```python
BAIRRO in (s.get("neighbourhood"), s.get("regionName"))
```

Mantém o imóvel se o **bairro** *ou* a **região** do QuintoAndar for Lourdes. Consequência prática: entram imóveis que o site classifica como "Centro", "Funcionários", "Santo Agostinho" etc., mas com `regionName = "Lourdes"` (e vice-versa). É uma decisão de negócio; para só o bairro estrito, trocar por `s.get("neighbourhood") == BAIRRO`.

### 5.6 `link(id_)`

`https://www.quintoandar.com.br/imovel/<id>/comprar` (ou `/alugar`). **Importante:** o link sem sufixo (`/imovel/<id>`) redireciona (301) para a versão **aluguel** do imóvel; se só existir venda, o usuário cai em "Imóvel desativado". Esse bug apareceu em produção no primeiro e-mail e foi corrigido.

### 5.7 `ativo(id_)` — verificação de status

Objetivo: não reportar anúncios desativados/fora do ar.

1. `GET` na página `link(id_)` (segue redirects automaticamente; até 3 tentativas, 2 s entre elas).
2. HTTP 404/410 → retorna `False` (anúncio inexistente/desativado). Outros erros HTTP/rede esgotando tentativas → retorna `True` (**fail-open**: prefere reportar a perder um imóvel por instabilidade).
3. Extrai `<script id="__NEXT_DATA__">` com regex e lê `props.pageProps.initialState.house.houseInfo.listings[]`, filtrando `businessContext == CONTEXTO`.
4. Retorna `True` somente se algum desses listings tem `status == "publicado"`. Se não houver listing do tipo → `False`. Se o JSON não tiver a estrutura esperada → `True` (fail-open).

Valores de `status` observados: `publicado`, `unpublished`. O `houseInfo.status` global pode ser diferente do status por tipo (um imóvel pode estar publicado para venda e despublicado para aluguel); por isso usa-se o status do listing do tipo correto.

### 5.8 `linha(s)`

Formata uma linha Markdown do relatório: tipo, endereço, bairro, preço (venda: `salePrice` + `iptuPlusCondominium`; aluguel: `rent` + `totalCost`), área, quartos, vagas e link.

### 5.9 `main()` — lógica de detecção

1. `imoveis` = `listar()` filtrado por `em_lourdes`. Se vazio → `sys.exit("Nenhum imóvel retornado: a API pode ter mudado.")` (alarme de quebra de contrato).
2. Carrega o estado (`SEEN`). Se o arquivo não existir → **primeira execução** (`primeira = True`): cria a base e **não reporta nada como novo**.
3. `novos` = imóveis cujo ID não está em `seen`.
4. Se não for a primeira execução: para cada candidato chama `ativo()`. Os **inativos** são removidos de `novos` e de `imoveis` — logo **não entram no `seen`**; se forem reativados depois, serão reportados como novos nesse momento. Os IDs ignorados vão para o `stderr`.
5. Atualiza o estado: para cada imóvel ativo faz `seen.setdefault(id, {"first_seen": hoje})` e atualiza `last_seen`, `preco` (`salePrice` ou `rent`) e `address`. Grava com `indent=1, ensure_ascii=False, sort_keys=True` (diffs estáveis no Git).
6. Imprime o relatório: cabeçalho, contagem de ativos e de IDs já vistos; depois a lista de novos, ou "Nenhum imóvel novo", ou a mensagem de primeira execução.

### 5.10 Formato do estado (`seen_venda.json`)

```json
{
 "892925696": {
  "address": "Rua Rio de Janeiro",
  "first_seen": "2026-11-28",
  "last_seen": "2026-12-04",
  "preco": 900000
 }
}
```

Estado atual: `seen_venda.json` com 179 IDs; `seen.json` (aluguel) com 102 IDs, congelado na carga inicial de 28/11/2026 (o aluguel não é executado pela rotina).

Nota de design: IDs que saem do ar **permanecem** no `seen` (só `last_seen` deixa de ser atualizado). O arquivo só cresce; não há remoção.

---

## 6. `scraper/status_codigos.py`

Utilitário para consultar o status por código (preparado para a comparação com a Privus).

```
python3 scraper/status_codigos.py 895897153 892898004 ...
python3 scraper/status_codigos.py --arquivo codigos.txt
```

Saída CSV: `codigo,venda,aluguel,status`.

- `status(codigo)` abre `/imovel/<codigo>/comprar` e `/imovel/<codigo>/alugar`; para cada um: 404/410 → `sem_anuncio`; senão lê `__NEXT_DATA__` e devolve `publicado`, `desativado` ou `sem_anuncio`. `status` geral = `ativo` se venda **ou** aluguel estiver `publicado`.
- `extrair_codigos(texto)`: extrai códigos de links `quintoandar.com.br/imovel/<id>` e números soltos de 6–10 dígitos (heurística; pode gerar falsos positivos).
- Falha de rede após 3 tentativas lança `RuntimeError`.
- Diferença de comportamento em relação a `ativo()` em `quintoandar.py`: aqui falha de parsing resulta em `desativado` (fail-closed), lá resulta em `True` (fail-open). Vale unificar.

Testado com: um imóvel só de venda (`publicado`/`sem_anuncio`), um só de aluguel e um ID inexistente (`inativo`).

---

## 7. Agendamento e entrega (camada de automação)

### 7.1 Rotina agendada

- Plataforma: Claude Code Remote (agendador "routines/triggers" em nuvem).
- Rotina ativa: `QuintoAndar Lourdes - imóveis à venda novos (v2)` — `trig_01EGsAEDpGBvM8mD6frEEEkq`.
- Cron: `CRON_TZ=America/Sao_Paulo 47 8 * * *` (todo dia às 08:47, horário de Brasília). Minuto 47 foi escolhido para evitar o pico no minuto 0.
- Modo: **persistente em sessão** (`persist_session: true`), ligada à sessão de desenvolvimento original. A cada disparo, o prompt armazenado é entregue a essa sessão como uma notificação; o agente (Claude) executa os passos manualmente com suas ferramentas (Bash, Gmail).
- Prompt armazenado (resumo): checkout/pull da branch → rodar `python3 scraper/quintoandar.py venda` → commit de `scraper/seen_venda.json` com mensagem `Atualiza imóveis à venda vistos YYYY-MM-DD` → push (sem PR) → enviar e-mail com o relatório (mesmo sem novidades) → relatar erros exatos.
- Rotina antiga: `trig_017BZ7CaQQTfpw7s9AinKmSW` (modo "sessão nova a cada disparo") foi **desativada**. Motivo: sessões novas nascem sem o repositório autorizado no proxy de Git, e o `git push` falhava com 403 (`brunofp01/testeclaudemobile is not in this session's authorized repository set`). O disparo de 29/11 confirmou o problema; o imóvel desse dia ficou sem estado salvo e foi reportado manualmente.

### 7.2 Persistência via Git

O estado é um arquivo no repositório. A cada execução o agente faz `git add scraper/seen_venda.json && git commit && git push origin ccr-3f79ada7-7psm94`. Cada dia gera um commit (`Atualiza imóveis à venda vistos <data>`). Não há PR automático. A branch de trabalho não é a branch padrão do repositório.

### 7.3 E-mail

- Conector: Gmail (servidor MCP), ferramenta `send_message`, enviando da conta Gmail do proprietário para ele mesmo.
- Assunto: `QuintoAndar Lourdes (venda) - N imóvel(is) novo(s) - DD/MM/AAAA`, ou `... - sem novidades - DD/MM/AAAA`.
- Corpo: `htmlBody` (HTML) + `body` (texto simples) com tipo, endereço, preço, condomínio+IPTU, área, quartos, vagas e link `.../comprar`.
- A redação do e-mail é feita pelo agente (LLM) a partir da saída do script; **não há template em código**. Isso significa que o texto pode variar levemente entre dias.

---

## 8. Histórico de decisões e correções (cronologia)

| Data | Evento |
|---|---|
| 28/11 | Bloqueio de rede para o QuintoAndar → criado ambiente com hosts liberados. Descoberta de que a página SSR só traz 24 de 651 imóveis, em ordem aleatória. |
| 28/11 | Descoberta do endpoint de busca por tentativa e erro; campo `locationDescriptions` obrigatório; `MOST_RECENT` funcional. Script inicial para aluguel; base de 102 imóveis. |
| 28/11 | Suporte a venda (`SALE`), campos distintos por modo, limite de offset ~1000 (janela). Base de venda: 162 imóveis. |
| 28/11 | Rotina diária criada (sessão nova por disparo). |
| 29/11 | Primeiro disparo: script ok, push 403 (sem repositório na sessão). Rotina recriada em modo persistente (v2); antiga desativada. |
| 29/11 | Envio de relatório por e-mail adicionado à rotina. |
| 29/11 | Bug de link: `/imovel/<id>` redirecionava para o anúncio de aluguel desativado. Corrigido para `/comprar`/`/alugar`; adicionada verificação `ativo()` antes de reportar. |
| 29/11 | Criado `status_codigos.py` para a comparação com a Privus. |
| 30/11–04/12 | Execuções diárias normais; 7, 5, 1, 0 e 3 imóveis novos, respectivamente. |

---

## 9. Limitações conhecidas e pontos de atenção para o revisor

1. **API não documentada e frágil.** Sem contrato, sem versionamento garantido; qualquer mudança no corpo, nos nomes de campos ou nas regras de paginação quebra o script. O script falha de forma "barulhenta" apenas se a lista vier vazia ou a requisição der erro HTTP persistente; mudanças de semântica (ex.: campo passa a vir nulo) não são detectadas.
2. **Definição de "novo" é "ID nunca visto", não "publicado hoje".** Como a API só entrega os 1.000 anúncios mais recentes da região (venda: ~2.100 no total), anúncios antigos que "voltam" à janela (ex.: republicados, ou que reentraram por reordenação) aparecem como novos. Observado nos relatórios de 30/11 e 01/12: vários IDs antigos (893…, 894…) listados como novos. Não há campo de data de publicação nos campos solicitados; investigar se a API expõe `firstPublicationDate`/similar (existe na página de detalhe: `firstPublicationDate`) para filtrar por data real.
3. **Base inicial de venda cobre só a janela dos 1.000 mais recentes** (162 imóveis de Lourdes em 28/11).
4. **Critério "Lourdes" (bairro OU região)** inclui imóveis classificados em outros bairros do QuintoAndar (Centro, Funcionários, Santo Agostinho). Confirmar com o negócio.
5. **Fail-open na verificação de status** em `quintoandar.py`: erro de rede ou parsing devolve "ativo". Pode reportar um anúncio desativado em caso de instabilidade; já o `status_codigos.py` faz o oposto (fail-closed em parsing).
6. **Custo de verificação:** uma requisição HTTP por candidato novo, sequencial e sem rate limiting explícito (aceitável com poucos novos por dia; relevante se a baseline for refeita com muitos candidatos).
7. **Concorrência/consistência do estado:** não há lock. Execuções simultâneas (ex.: rotina + execução manual) podem sobrescrever `seen_venda.json`. Um conflito de merge no Git é possível se duas sessões commitarem na mesma branch.
8. **`seen.json` (aluguel) congelado** em 28/11; se o modo aluguel for reativado, o primeiro dia reportará como novo tudo que surgiu desde então (inclui verificação de status de todos).
9. **Dados com anomalias do próprio anúncio** não são tratados (ex.: um imóvel veio com condomínio+IPTU de R$ 2; o valor é reproduzido como veio).
10. **Dependência da sessão do agente.** A rotina está presa a uma sessão específica do Claude Code Remote. Se a sessão for arquivada/reciclada ou o container refeito, a rotina precisa reclonar o repositório e o conector do Gmail precisa estar disponível. Falhas de push ou de e-mail só são visíveis na resposta da sessão.
11. **O e-mail e a execução são feitos por um agente LLM**, não por um job determinístico. Para produção recomenda-se migrar a execução para um agendador determinístico (cron/GitHub Actions/Cloud Run + Cloud Scheduler), com envio de e-mail via SMTP/API própria (ver seção 11).
12. **Sem testes automatizados, sem logging estruturado, sem monitoramento/alerta** de falhas (o aviso de erro depende do agente reportar).
13. **Privacidade:** o e-mail do proprietário e os relatórios são tratados como dados do usuário; não há credenciais no repositório. O arquivo de estado contém apenas IDs, endereços (logradouro) e preços de anúncios públicos.
14. **Conformidade:** raspagem de API interna e de páginas do QuintoAndar pode conflitar com termos de uso/robots.txt. Revisar antes de ampliar a frequência/escopo ou usar comercialmente.
15. Arquivos `__pycache__/` são ignorados via `.gitignore`.

---

## 10. Comparação com a Privus (não concluída)

Pedido: cruzar os imóveis cadastrados na Privus (privusimoveis.com.br) com o QuintoAndar, gerar uma planilha com (a) código QuintoAndar, (b) código Privus, (c) status ativo/inativo no QuintoAndar, e enviar por e-mail. Regra de negócio: a Privus usa o **mesmo código referencial do QuintoAndar**; o código pode estar no link do imóvel no QuintoAndar (IDs começando com 8) ou no texto do anúncio (números variados).

Status:
- O site da Privus é uma SPA (Vite + React, PWA) que carrega os dados de um backend **Supabase** (a URL do projeto aparece no HTML). O HTML inicial não contém imóveis.
- Ler o catálogo exigiria a chave de acesso (anon/publishable) embutida no bundle JavaScript. A tentativa de extraí-la foi **bloqueada pela política de permissões da sessão** e **não foi contornada**.
- Caminhos para destravar: (1) exportação do catálogo (CSV/planilha) com código e link/texto do anúncio; (2) URL do Supabase + chave de leitura fornecida pelo proprietário por canal seguro, com o nome da tabela; (3) autorização explícita para usar a chave pública que o próprio site usa.
- Já pronto: `status_codigos.py` (consulta de status por código) e `extrair_codigos()`. Falta: leitura do catálogo da Privus, regra de cruzamento de códigos, geração da planilha (XLSX/CSV) e envio por e-mail com anexo.

Cuidado para o desenvolvedor: números soltos de 6–10 dígitos em textos de anúncio podem ser telefones, áreas, valores etc.; é preciso validar contra o QuintoAndar (a página existe? o endereço confere?) antes de aceitar um código.

---

## 11. Sugestões para produtização

1. **Execução determinística:** GitHub Actions agendado (`cron`) ou Cloud Run Job + Cloud Scheduler rodando `quintoandar.py`; estado em banco (SQLite/Postgres/Firestore) ou arquivo em armazenamento de objetos em vez de commits diários.
2. **E-mail:** SMTP/API (SES, SendGrid, Gmail API com OAuth próprio) com template HTML em código; incluir lista de anúncios removidos (diferença entre `last_seen` e hoje).
3. **Data real de publicação:** descobrir na API (ou na página de detalhe: `firstPublicationDate`) um campo de data e usar `publicado nos últimos N dias` em vez de apenas "ID nunca visto".
4. **Remover limitação da janela:** particionar a busca (faixa de preço, quartos, tipo de imóvel) para ultrapassar o teto de 1.000 resultados, se a lista completa for necessária.
5. **Robustez:** validação de esquema da resposta (campos obrigatórios), alertas quando os campos mudarem, backoff exponencial, `User-Agent` identificável, respeito a limites de taxa, testes unitários com respostas gravadas (fixtures).
6. **Unificar** `ativo()` e `status_codigos.py` em um módulo único e decidir a política de falha (fail-open × fail-closed).
7. **Observabilidade:** logs estruturados, métricas (nº de ativos, novos, ignorados, latência) e alerta em caso de falha ou de queda abrupta do total.
8. **Configuração externa:** bairro, slug, coordenadas, modo e destinatário via arquivo de configuração/variáveis de ambiente (hoje estão fixos no código).

---

## 12. Referência rápida de arquivos

```
.
├── index.html, style.css, script.js     # landing page de exemplo (fora do escopo do scraper)
├── .gitignore                           # ignora __pycache__/
├── docs/
│   └── DOCUMENTACAO_PLATAFORMA.md       # este documento
└── scraper/
    ├── quintoandar.py                   # monitor de imóveis novos (venda/aluguel)
    ├── status_codigos.py                # status por código do QuintoAndar
    ├── seen_venda.json                  # estado do modo venda (179 IDs em 04/12/2026)
    ├── seen.json                        # estado do modo aluguel (102 IDs, congelado)
    └── README.md                        # resumo de uso
```

### Dependências
Python 3.x padrão (`urllib`, `json`, `re`, `ssl`, `time`, `csv`, `datetime`). Nenhum pacote de terceiros.

### Como executar manualmente
```
python3 scraper/quintoandar.py venda
python3 scraper/status_codigos.py 895897153
```
Se o ambiente exigir proxy/CA customizada: `export SSL_CERT_FILE=/caminho/ca-bundle.crt` (e `HTTPS_PROXY` quando aplicável).
