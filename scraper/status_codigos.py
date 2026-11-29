#!/usr/bin/env python3
"""Consulta o status de códigos do QuintoAndar (venda e aluguel).

Uso: python3 scraper/status_codigos.py 895897153 892898004 ...
     python3 scraper/status_codigos.py --arquivo codigos.txt   (um código por linha)
Saída CSV: codigo,venda,aluguel,status
  venda/aluguel: publicado | desativado | sem_anuncio ; status: ativo se algum estiver publicado.
Também extrai códigos de textos/links: use extrair_codigos(texto).
"""
import csv, json, os, re, ssl, sys, time, urllib.error, urllib.request

CTX = ssl.create_default_context(cafile=os.environ.get("SSL_CERT_FILE") or None)


def extrair_codigos(texto):
    """Pega códigos de links /imovel/<id> do QuintoAndar ou números soltos de 6+ dígitos."""
    achados = re.findall(r"quintoandar\.com\.br/imovel/(\d+)", texto)
    achados += re.findall(r"(?<!\d)(\d{6,10})(?!\d)", texto)
    return list(dict.fromkeys(achados))


def _pagina(codigo, tipo):
    req = urllib.request.Request(f"https://www.quintoandar.com.br/imovel/{codigo}/{tipo}",
                                 headers={"User-Agent": "Mozilla/5.0 Chrome/120"})
    for t in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30, context=CTX) as r:
                return r.read().decode("utf-8", "ignore")
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):
                return None
            time.sleep(2)
        except Exception:
            time.sleep(2)
    raise RuntimeError(f"falha ao consultar {codigo}")


def status(codigo):
    res = {}
    for tipo, ctx in (("comprar", "SALE"), ("alugar", "RENT")):
        html = _pagina(codigo, tipo)
        if html is None:
            res[tipo] = "sem_anuncio"
            continue
        m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
        try:
            ls = json.loads(m.group(1))["props"]["pageProps"]["initialState"]["house"]["houseInfo"]["listings"]
            st = [l["status"] for l in ls if l["businessContext"] == ctx]
            res[tipo] = "publicado" if "publicado" in st else ("desativado" if st else "sem_anuncio")
        except Exception:
            res[tipo] = "desativado"
    return res["comprar"], res["alugar"]


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["--arquivo"]:
        args = extrair_codigos(open(args[1]).read())
    w = csv.writer(sys.stdout)
    w.writerow(["codigo", "venda", "aluguel", "status"])
    for c in args:
        v, a = status(c)
        w.writerow([c, v, a, "ativo" if "publicado" in (v, a) else "inativo"])
