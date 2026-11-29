#!/usr/bin/env python3
"""Monitora imóveis novos para alugar em Lourdes (Belo Horizonte) no QuintoAndar.

Uso:  python3 scraper/quintoandar.py [venda|aluguel]   (padrão: venda)
- Consulta a API de busca do site (ordenada por mais recentes) e filtra por bairro.
- Compara com scraper/seen.json. Na 1ª execução só cria a base (nada é "novo").
- Imprime um relatório em Markdown com os imóveis novos e atualiza seen.json.
"""
import json, os, re, ssl, sys, time, urllib.error, urllib.request
from datetime import date

API = "https://apigw.prod.quintoandar.com.br/house-listing-search/v2/search/list"
SLUG = "lourdes-belo-horizonte-mg-brasil"
BAIRRO = "Lourdes"
PAGE = 100
JANELA = 1000  # a API recusa offsets acima disso; basta, pois a lista vem dos mais recentes
HERE = os.path.dirname(os.path.abspath(__file__))
MODO = sys.argv[1] if len(sys.argv) > 1 else "venda"
if MODO not in ("venda", "aluguel"):
    sys.exit("Modo deve ser 'venda' ou 'aluguel'")
CONTEXTO = {"venda": "SALE", "aluguel": "RENT"}[MODO]
URL_BASE = {"venda": "comprar", "aluguel": "alugar"}[MODO]
SEEN = os.path.join(HERE, "seen.json" if MODO == "aluguel" else "seen_venda.json")
FIELDS = ["id", "type", "area", "bedrooms", "parkingSpaces", "iptuPlusCondominium",
          "address", "neighbourhood", "regionName", "city"]
FIELDS += ["salePrice"] if MODO == "venda" else ["rent", "totalCost"]


def fetch(offset):
    body = {
        "context": {"mapShowing": False, "listShowing": True, "isSSR": False},
        "filters": {"businessContext": CONTEXTO, "location": {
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
        if offset >= min(hits["total"]["value"], JANELA) or not hits["hits"]:
            return list(itens.values())


def link(id_):
    # O link sem /comprar|/alugar redireciona para o tipo errado (pode cair em anúncio desativado).
    return f"https://www.quintoandar.com.br/imovel/{id_}/{URL_BASE}"


def ativo(id_):
    """True se o anúncio deste tipo (venda/aluguel) está publicado e a página abre.
    Em erro de rede/parsing assume True, para não perder imóvel por falha momentânea."""
    req = urllib.request.Request(link(id_), headers={"User-Agent": "Mozilla/5.0 Chrome/120"})
    ctx = ssl.create_default_context(cafile=os.environ.get("SSL_CERT_FILE") or None)
    for tentativa in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30, context=ctx) as r:
                html = r.read().decode("utf-8", "ignore")
            break
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):
                return False
            time.sleep(2)
        except Exception:
            time.sleep(2)
    else:
        return True
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        return True
    try:
        info = json.loads(m.group(1))["props"]["pageProps"]["initialState"]["house"]["houseInfo"]
        status = [l["status"] for l in info["listings"] if l["businessContext"] == CONTEXTO]
    except (KeyError, TypeError, ValueError):
        return True
    return "publicado" in status if status else False


def em_lourdes(s):
    return BAIRRO in (s.get("neighbourhood"), s.get("regionName"))


def linha(s):
    if MODO == "venda":
        preco = f"venda R$ {s.get('salePrice')}, cond.+IPTU R$ {s.get('iptuPlusCondominium')}"
    else:
        preco = f"aluguel R$ {s.get('rent')}, total R$ {s.get('totalCost')}"
    return (f"- **{s.get('type','Imóvel')}** em {s.get('address','?')} "
            f"({s.get('neighbourhood')}) — {preco}, {s.get('area')} m², "
            f"{s.get('bedrooms')} quarto(s), {s.get('parkingSpaces')} vaga(s) — "
            + link(s["id"]))


def main():
    hoje = date.today().isoformat()
    imoveis = [s for s in listar() if em_lourdes(s)]
    if not imoveis:
        sys.exit("Nenhum imóvel retornado: a API pode ter mudado.")
    seen = json.load(open(SEEN)) if os.path.exists(SEEN) else None
    primeira = seen is None
    seen = seen or {}
    novos = [s for s in imoveis if s["id"] not in seen]
    if not primeira:
        inativos = [s for s in novos if not ativo(s["id"])]
        # inativos não entram em seen: se forem reativados, serão reportados então
        novos = [s for s in novos if s not in inativos]
        imoveis = [s for s in imoveis if s not in inativos]
        if inativos:
            print(f"(ignorados {len(inativos)} anúncio(s) desativado(s): "
                  + ", ".join(s["id"] for s in inativos) + ")", file=sys.stderr)
    for s in imoveis:
        seen.setdefault(s["id"], {"first_seen": hoje})
        seen[s["id"]].update(last_seen=hoje, preco=s.get("salePrice" if MODO == "venda" else "rent"), address=s.get("address"))
    json.dump(seen, open(SEEN, "w"), indent=1, ensure_ascii=False, sort_keys=True)
    print(f"# QuintoAndar — {MODO} em {BAIRRO} ({hoje})")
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
