import hashlib
import json
import os
import re
import shutil
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

PAGES_DIR = ROOT / "dist-pages" / "ssiptv"
PAGES_HEADERS_PATH = ROOT / "dist-pages" / "_headers"

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "*/*",
}

TERMOS_BLOQUEADOS = (
    "xxx", "adulto", "adult", "porn", "sex", "erotic", "erotico", "erótico",
    "hentai", "playboy", "xvideos", "xnxx", "redtube", "cam4", "chaturbate",
    "onlyfans", "18+", "hot tv", "portugal", "24h", "24 horas", "1080p",
)


def montar_headers_download() -> dict[str, str]:
    headers = dict(DEFAULT_HEADERS)
    ua = os.getenv("M3U_USER_AGENT", "").strip()
    ref = os.getenv("M3U_REFERER", "").strip()
    if ua:
        headers["User-Agent"] = ua
    if ref:
        headers["Referer"] = ref
    return headers


def escrever_atomico(caminho: Path, conteudo: str) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    tmp = caminho.with_suffix(caminho.suffix + ".tmp")
    tmp.write_text(conteudo, encoding="utf-8")
    tmp.replace(caminho)


def normalizar(texto: str) -> str:
    if not texto:
        return ""
    nfkd = unicodedata.normalize("NFKD", texto)
    sem_acento = "".join(c for c in nfkd if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", sem_acento).strip().lower()


def slugify(texto: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", normalizar(texto)).strip("-")
    return s[:80] or "geral"


def eh_bloqueado(grupo: str, titulo: str, url: str) -> bool:
    g = grupo.lower()
    t = titulo.lower()
    u = url.lower()
    for termo in TERMOS_BLOQUEADOS:
        if termo in g or termo in t or termo in u:
            return True
    if g.startswith(("pt ", "pt|", "pt:", "[pt]")) or t.startswith(("pt ", "pt|", "pt:", "[pt]")):
        return True
    return False


def carregar_urls() -> list[str]:
    urls = []
    for var in ("M3U_FONTE_URL", "M3U_RESERVA_URL"):
        val = os.getenv(var, "").strip()
        if val:
            urls.append(val)

    extras_env = os.getenv("NOVAS_LISTAS", "").strip()
    if extras_env:
        for item in re.split(r"[\s,;]+", extras_env):
            if item.startswith("http"):
                urls.append(item.strip())

    extras_file = DATA_DIR / "listas_extras.txt"
    if extras_file.exists():
        for linha in extras_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            linha = linha.strip()
            if linha and not linha.startswith("#") and linha.startswith("http"):
                urls.append(linha)

    return list(dict.fromkeys(urls))


def baixar_m3u(url: str, headers: dict[str, str], timeout: int = 25) -> str | None:
    try:
        resp = requests.get(url, headers=headers, timeout=timeout)
        if resp.status_code == 200 and "#EXTM3U" in resp.text[:500]:
            return resp.text
        print(f"[AVISO] HTTP {resp.status_code} ou M3U inválido em: {url[:60]}...")
    except Exception as exc:
        print(f"[ERRO] Falha ao baixar {url[:60]}...: {exc}")
    return None


def parse_m3u(texto: str) -> list[dict]:
    linhas = [l.strip() for l in texto.splitlines() if l.strip()]
    itens = []
    info_atual = None

    for linha in linhas:
        if linha.startswith("#EXTINF"):
            info_atual = linha
        elif not linha.startswith("#") and info_atual:
            nome = info_atual.split(",")[-1].strip()
            grupo_m = re.search(r'group-title="([^"]*)"', info_atual)
            logo_m = re.search(r'tvg-logo="([^"]*)"', info_atual)
            tvg_m = re.search(r'tvg-id="([^"]*)"', info_atual)
            grupo = grupo_m.group(1) if grupo_m else "Geral"

            if eh_bloqueado(grupo, nome, linha):
                info_atual = None
                continue

            itens.append(
                {
                    "extinf": info_atual,
                    "url": linha,
                    "nome": nome,
                    "grupo": grupo,
                    "logo": logo_m.group(1) if logo_m else "",
                    "tvg_id": tvg_m.group(1) if tvg_m else "",
                }
            )
            info_atual = None
    return itens


def classificar_item(item: dict) -> str:
    texto = f"{item['grupo']} {item['url']}".lower()
    if "/series/" in texto or any(k in texto for k in ("série", "serie", "novela", "dorama", "anime")):
        return "series"
    if "/movie/" in texto or any(ext in texto for ext in (".mp4", ".mkv", ".avi", ".mov")) or any(
        k in texto for k in ("filme", "cinema", "vod")
    ):
        return "filmes"
    return "streams"


def gerar_m3u(itens: list[dict]) -> str:
    linhas = ["#EXTM3U"]
    for it in itens:
        linhas.append(it["extinf"])
        linhas.append(it["url"])
    return "\n".join(linhas) + "\n"


def extrair_temp_ep(nome: str) -> tuple[int, int]:
    m_t = re.search(r"(?:S|T|TEMPORADA\s*)0*(\d{1,2})", nome, re.I) or re.search(r"\b0*(\d{1,2})x\d{1,4}\b", nome, re.I)
    m_e = re.search(r"(?:E|EP\.?|EPIS[ÓO]DIO|CAP\.?|x)\s*0*(\d{1,4})\b", nome, re.I)
    return (int(m_t.group(1)) if m_t else 1, int(m_e.group(1)) if m_e else 9999)


def exportar_para_pages(todos_itens: list[dict], versao_str: str) -> dict:
    if PAGES_DIR.exists():
        shutil.rmtree(PAGES_DIR)
    (PAGES_DIR / "streams").mkdir(parents=True, exist_ok=True)
    (PAGES_DIR / "filmes").mkdir(parents=True, exist_ok=True)
    (PAGES_DIR / "series").mkdir(parents=True, exist_ok=True)

    grupos_streams: dict[str, dict] = {}
    grupos_filmes: dict[str, dict] = {}
    grupos_series: dict[str, dict] = {}
    busca_idx: list[dict] = []

    for item in todos_itens:
        cat = classificar_item(item)
        g_orig = item["grupo"] or "Geral"
        g_slug = slugify(g_orig)
        logo = item["logo"]

        if cat == "streams":
            g = grupos_streams.setdefault(g_slug, {"slug": g_slug, "grupoOriginal": g_orig, "logo": logo, "itens": []})
            if not g["logo"] and logo:
                g["logo"] = logo
            g["itens"].append(item)
            if len(busca_idx) < 8000:
                busca_idx.append({"t": "streams", "n": item["nome"], "g": g_orig, "gs": g_slug, "l": logo, "u": item["url"]})
        elif cat == "filmes":
            g = grupos_filmes.setdefault(g_slug, {"slug": g_slug, "grupoOriginal": g_orig, "logo": logo, "itens": []})
            if not g["logo"] and logo:
                g["logo"] = logo
            g["itens"].append(item)
            if len(busca_idx) < 8000:
                busca_idx.append({"t": "filmes", "n": item["nome"], "g": g_orig, "gs": g_slug, "l": logo, "u": item["url"]})
        else:
            nome_serie = re.sub(r"\s*[-–|]?\s*(S\d{1,2}\s*E\d{1,4}|T\d{1,2}\s*E\d{1,4}|\d{1,2}x\d{1,4}).*$", "", item["nome"], flags=re.I).strip() or item["nome"]
            s_slug = slugify(nome_serie)
            num_t, num_e = extrair_temp_ep(item["nome"])
            gs = grupos_series.setdefault(g_slug, {"slug": g_slug, "grupoOriginal": g_orig, "logo": logo, "series": {}})
            if not gs["logo"] and logo:
                gs["logo"] = logo
            so = gs["series"].setdefault(s_slug, {"slug": s_slug, "nomeSerie": nome_serie, "logo": logo, "temps": {}})
            if not so["logo"] and logo:
                so["logo"] = logo
            so["temps"].setdefault(num_t, []).append((num_e, item))
            if len(busca_idx) < 8000 and num_t == 1 and num_e in (1, 9999):
                busca_idx.append({"t": "series", "n": nome_serie, "g": g_orig, "gs": g_slug, "ss": s_slug, "l": logo})

    index_streams = []
    for g_slug, g in grupos_streams.items():
        escrever_atomico(PAGES_DIR / "streams" / f"{g_slug}.m3u", gerar_m3u(g["itens"]))
        index_streams.append({"slug": g_slug, "grupoOriginal": g["grupoOriginal"], "logo": g["logo"], "qtd": len(g["itens"])})
    escrever_atomico(PAGES_DIR / "index_streams.json", json.dumps(index_streams, ensure_ascii=False))

    index_filmes = []
    for g_slug, g in grupos_filmes.items():
        escrever_atomico(PAGES_DIR / "filmes" / f"{g_slug}.m3u", gerar_m3u(g["itens"]))
        index_filmes.append({"slug": g_slug, "grupoOriginal": g["grupoOriginal"], "logo": g["logo"], "qtd": len(g["itens"])})
    escrever_atomico(PAGES_DIR / "index_filmes.json", json.dumps(index_filmes, ensure_ascii=False))

    index_series = []
    for g_slug, g in grupos_series.items():
        g_dir = PAGES_DIR / "series" / g_slug
        lista_series = []
        for s_slug, so in g["series"].items():
            s_dir = g_dir / s_slug
            temps_meta = []
            for num_t in sorted(so["temps"].keys()):
                eps = [x[1] for x in sorted(so["temps"][num_t], key=lambda x: (x[0], x[1]["nome"]))]
                escrever_atomico(s_dir / f"t{num_t}.m3u", gerar_m3u(eps))
                temps_meta.append({"num": num_t, "qtd": len(eps), "arquivo": f"t{num_t}.m3u"})
            escrever_atomico(s_dir / "index.json", json.dumps({"nomeSerie": so["nomeSerie"], "logo": so["logo"], "temporadas": temps_meta}, ensure_ascii=False))
            lista_series.append({"slug": s_slug, "nomeSerie": so["nomeSerie"], "logo": so["logo"]})
        escrever_atomico(g_dir / "index.json", json.dumps(lista_series, ensure_ascii=False))
        index_series.append({"slug": g_slug, "grupoOriginal": g["grupoOriginal"], "logo": g["logo"], "qtd": len(lista_series)})
    escrever_atomico(PAGES_DIR / "index_series.json", json.dumps(index_series, ensure_ascii=False))

    escrever_atomico(PAGES_DIR / "busca.json", json.dumps(busca_idx, ensure_ascii=False))

    manifest = {
        "versao": versao_str,
        "streams_grupos": len(index_streams),
        "filmes_grupos": len(index_filmes),
        "series_grupos": len(index_series),
    }
    escrever_atomico(PAGES_DIR / "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))

    escrever_atomico(
        PAGES_HEADERS_PATH,
        "/*\n"
        "  Access-Control-Allow-Origin: *\n"
        "  Cache-Control: public, max-age=3600\n\n"
        "/ssiptv/*.json\n"
        "  Content-Type: application/json; charset=utf-8\n\n"
        "/ssiptv/*.m3u\n"
        "  Content-Type: audio/x-mpegurl; charset=utf-8\n",
    )
    return manifest


def main() -> None:
    modo = "aovivo"
    if "--modo" in sys.argv:
        idx = sys.argv.index("--modo")
        if idx + 1 < len(sys.argv):
            modo = sys.argv[idx + 1]

    urls = carregar_urls()
    if not urls:
        print("[AVISO] Nenhuma URL configurada em Secrets ou data/listas_extras.txt.")
        sys.exit(0)

    headers = montar_headers_download()
    todos_itens = []
    urls_vistas = set()

    for url in urls:
        conteudo = baixar_m3u(url, headers=headers)
        if not conteudo:
            continue
        for item in parse_m3u(conteudo):
            if item["url"] in urls_vistas:
                continue
            urls_vistas.add(item["url"])
            todos_itens.append(item)

    if not todos_itens:
        print("[FALLBACK] Nenhuma fonte respondeu com sucesso. Mantendo listas anteriores.")
        sys.exit(0)

    aovivo = [i for i in todos_itens if classificar_item(i) == "streams"]
    m3u_aovivo = gerar_m3u(aovivo)

    escrever_atomico(ROOT / "aovivo.m3u", m3u_aovivo)
    escrever_atomico(ROOT / "canais.m3u", m3u_aovivo)

    canais_json = [
        {"nome": i["nome"], "grupo": i["grupo"], "logo": i["logo"], "tvg_id": i["tvg_id"]}
        for i in aovivo
    ]
    escrever_atomico(DATA_DIR / "canais.json", json.dumps(canais_json, ensure_ascii=False, indent=2))
    escrever_atomico(
        ROOT / "epg-leve.json",
        json.dumps({"updated_at": datetime.now(timezone.utc).isoformat(), "canais": len(aovivo)}, ensure_ascii=False),
    )
    escrever_atomico(ROOT / "eventos-extra.json", json.dumps([], ensure_ascii=False))

    versao_str = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    manifest = exportar_para_pages(todos_itens, versao_str)

    versao_path = ROOT / "versao.json"
    versao = json.loads(versao_path.read_text(encoding="utf-8")) if versao_path.exists() else {}
    versao.update(
        {
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "modo_ultimo": modo,
            "aovivo_count": len(aovivo),
            "aovivo_sha256": hashlib.sha256(m3u_aovivo.encode("utf-8")).hexdigest()[:16],
            "pages_manifest": manifest,
        }
    )
    escrever_atomico(versao_path, json.dumps(versao, ensure_ascii=False, indent=2))
    print(f"[OK] {len(aovivo)} canais ao vivo salvos | Pages: {manifest}")


if __name__ == "__main__":
    main()
