#!/usr/bin/env python3
"""Monitora imóveis novos para alugar em Lourdes (Belo Horizonte) no QuintoAndar.

Uso:  python3 scraper/quintoandar.py
- Consulta a API de busca do site (ordenada por mais recentes) e filtra por bairro.
- Compara com scraper/seen.json. Na 1ª execução só cria a base (nada é "novo").
- Imprime um relatório em Markdown com os imóveis novos e atualiza seen.json.
"""
import json, os, ssl, sys, time, urllib.request
from datetime import date

API = "https://apigw.prod.quintoandar.com.br/house-listing-search/v2/search/list"
SLUG = "lourdes-belo-horizonte-mg-brasil"
BAIRRO = "Lourdes"
PAGE = 100
FIELDS = ["id", "type", "area", "bedrooms", "parkingSpaces", "rent", "totalCost",
          "iptuPlusCondominium", "address", "neighbourhood", "regionName", "city"]
HERE = os.path.dirname(os.path.abspath(__file__))
SEEN = os.path.join(HERE, "seen.json")


def fetch(offset):
    body = {
        "context": {"mapShowing": False, "listShowing": True, "isSSR": False},
        "filters": {"businessContext": "RENT", "location": {
            "coordinate": {"lat": -19.930935, "lng": -43.942724},
            "neighborhood": BAIRRO, "city": "Belo Horizonte", "countryCode": "BR"}},
        "sorting": {"criteria": "MOST_RECENT", "order": "DESC"},
        "pagination": {"pageSize": PAGE, "offset": offset},
        "slug": SLUG, "fields": FIELDS,
        "locationDescriptions": [{"description": SLUG}],
    }
    req = urllib.request.Request(API, json.dumps(body).encode(), {
        "Content-Type": "application/json", "User-Agent": "Mozilla/5.0 Chrome/120"})
    ctx = ssl.create_default_context(cafile=os.environ.get("SSL_CERT_FILE") or None)
    for tentativa in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30, context=ctx) as r:
                return json.load(r)["hits"]
        except Exception as e:
            if tentativa == 2:
                raise
            time.sleep(3 * (tentativa + 1))


def listar():
    itens, offset = {}, 0
    while True:
        hits = fetch(offset)
        for h in hits["hits"]:
            s = h["_source"]
            s["id"] = str(h["_id"])
            itens[s["id"]] = s
        offset += PAGE
        if offset >= hits["total"]["value"] or not hits["hits"]:
            return list(itens.values())


def em_lourdes(s):
    return BAIRRO in (s.get("neighbourhood"), s.get("regionName"))


def linha(s):
    return (f"- **{s.get('type','Imóvel')}** em {s.get('address','?')} "
            f"({s.get('neighbourhood')}) — aluguel R$ {s.get('rent')}, "
            f"total R$ {s.get('totalCost')}, {s.get('area')} m², "
            f"{s.get('bedrooms')} quarto(s), {s.get('parkingSpaces')} vaga(s) — "
            f"https://www.quintoandar.com.br/imovel/{s['id']}")


def main():
    hoje = date.today().isoformat()
    imoveis = [s for s in listar() if em_lourdes(s)]
    if not imoveis:
        sys.exit("Nenhum imóvel retornado: a API pode ter mudado.")
    seen = json.load(open(SEEN)) if os.path.exists(SEEN) else None
    primeira = seen is None
    seen = seen or {}
    novos = [s for s in imoveis if s["id"] not in seen]
    for s in imoveis:
        seen.setdefault(s["id"], {"first_seen": hoje})
        seen[s["id"]].update(last_seen=hoje, rent=s.get("rent"), address=s.get("address"))
    json.dump(seen, open(SEEN, "w"), indent=1, ensure_ascii=False, sort_keys=True)
    print(f"# QuintoAndar — aluguel em {BAIRRO} ({hoje})")
    print(f"{len(imoveis)} imóveis ativos; {len(seen)} já vistos no total.\n")
    if primeira:
        print("Primeira execução: base criada, nenhum imóvel marcado como novo.")
    elif novos:
        print(f"## {len(novos)} imóvel(is) novo(s)\n")
        print("\n".join(linha(s) for s in novos))
    else:
        print("Nenhum imóvel novo desde a última execução.")


if __name__ == "__main__":
    main()
