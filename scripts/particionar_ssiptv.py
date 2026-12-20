import json
import os
import re
import shutil
import unicodedata
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

# Variáveis de ambiente (configure nos Secrets do GitHub)
M3U_ORIGINAL_URL = os.getenv("M3U_ORIGINAL_URL", "").strip()
M3U_RESERVA_URL = os.getenv("M3U_RESERVA_URL", "").strip()
M3U_USER_AGENT = os.getenv("M3U_USER_AGENT", "VLC/3.0.20 LibVLC/3.0.20").strip()
M3U_REFERER = os.getenv("M3U_REFERER", "").strip()

BASE_DIR = Path(__file__).resolve().parent.parent
SAIDA_DIR = BASE_DIR / "dist-pages" / "ssiptv"
HEADERS_PATH = BASE_DIR / "dist-pages" / "_headers"
LOCAL_FALLBACK = BASE_DIR / "listas" / "entrada.m3u"

TERMOS_BLOQUEADOS = (
    "xxx", "adulto", "adult", "porn", "sex", "erotic", "erotico", "erótico",
    "hentai", "playboy", "xvideos", "xnxx", "redtube", "cam4", "chaturbate",
    "onlyfans", "18+", "hot tv", "portugal", "24h", "24 horas", "1080p"
)

SIGLAS = {
    "tv", "hbo", "espn", "sbt", "ufc", "nba", "nfl", "mlb",
    "amc", "axn", "tnt", "fox", "fx", "cnn", "bbc", "hd", "fhd", "4k", "uhd", "br", "sp", "rj"
}
MINUSCULAS = {"e", "de", "da", "do", "das", "dos", "em", "no", "na", "nos", "nas", "por", "com"}


def normalizar(texto: str) -> str:
    if not texto:
        return ""
    nfkd = unicodedata.normalize("NFKD", texto)
    sem_acento = "".join(c for c in nfkd if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", sem_acento).strip().lower()


def slugify(texto: str) -> str:
    s = normalizar(texto)
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:80] or "geral"


def extrair_attr(linha: str, attr: str) -> str:
    m = re.search(rf'{re.escape(attr)}="([^"]*)"', linha)
    return m.group(1).strip() if m else ""


def otimizar_logo(logo: str) -> str:
    if not logo:
        return ""
    limpa = logo.strip()
    if not limpa.startswith("http"):
        return ""
    if "flaticon.com" in limpa.lower():
        return ""
    if "image.tmdb.org/t/p/" in limpa:
        limpa = re.sub(r"/t/p/[^/]+/", "/t/p/w300/", limpa)
    return limpa.replace('"', "'")


def eh_bloqueado(grupo: str, titulo: str, url: str) -> bool:
    alvo_g = grupo.lower()
    alvo_t = titulo.lower()
    alvo_u = url.lower()
    for termo in TERMOS_BLOQUEADOS:
        if termo in alvo_g or termo in alvo_t or termo in alvo_u:
            return True
    if alvo_g.startswith(("pt ", "pt|", "pt:", "[pt]")) or alvo_t.startswith(("pt ", "pt|", "pt:", "[pt]")):
        return True
    return False


def formatar_nome_grupo(nome: str) -> str:
    limpo = re.sub(r"^(SERIES|SÉRIES|NOVELAS|ANIMES|ANIMAÇÃO|DORAMAS|FILMES|CANAIS|TV)\s*\|\s*", "", nome or "", flags=re.I)
    limpo = re.sub(r"\s*\|\s*", " • ", limpo)
    limpo = re.sub(r"\s{2,}", " ", limpo).strip()
    if not limpo:
        return "Geral"
    palavras = []
    for p in limpo.lower().split(" "):
        if not p:
            continue
        if p in MINUSCULAS:
            palavras.append(p)
        elif p in SIGLAS:
            palavras.append(p.upper())
        else:
            palavras.append(p.capitalize())
    res = " ".join(palavras)
    return res[0].upper() + res[1:] if res else "Geral"


def limpar_titulo(titulo: str, modo: str) -> str:
    limpo = (titulo or "").strip()
    if not limpo:
        return ""
    if modo == "filme":
        limpo = re.sub(
            r"[\[\(][^\]\)]*(2160p|1080p|720p|480p|4k|uhd|hdr|bluray|blu-ray|web-?dl|webrip|hdrip|cam|ts|dublado|dual|legendado|leg|nac|pt-?br)[^\]\)]*[\]\)]",
            " ", limpo, flags=re.I
        )
        limpo = re.sub(
            r"\b(2160p|1080p|720p|480p|4k|uhd|hdr|x264|x265|h\.?264|h\.?265|hevc|aac|ac3|dts|bluray|blu-ray|web-?dl|webrip|hdrip|remux)\b",
            " ", limpo, flags=re.I
        )
    elif modo == "canal":
        limpo = re.sub(r"\s*[\[\(][^\]\)]*(fhd|hd|sd|4k|uhd|hevc|h265|br|pt)[^\]\)]*[\]\)]\s*", " ", limpo, flags=re.I)
        limpo = re.sub(r"\s+(fhd|hd|sd|4k|uhd|hevc|h265)\b", "", limpo, flags=re.I)
    limpo = limpo.replace(",", " -")
    limpo = re.sub(r"\s{2,}", " ", limpo).strip(" -–|:•")
    return limpo or titulo


def extrair_dados_serie(titulo: str):
    m_temp = re.search(r"(?:S|T|TEMPORADA\s*)0*(\d{1,2})(?:\s*E|\s*EP|\s*CAP|x|\b)", titulo, re.I) or re.search(r"\b0*(\d{1,2})x\d{1,4}\b", titulo, re.I)
    num_temp = int(m_temp.group(1)) if m_temp else 1
    m_ep = re.search(r"(?:E|EP\.?|EPIS[ÓO]DIO|CAP\.?|CAP[ÍI]TULO|x)\s*0*(\d{1,4})\b", titulo, re.I)
    num_ep = int(m_ep.group(1)) if m_ep else 9999
    nome_bruto = re.sub(r"\s*[-–|]?\s*(S\d{1,2}\s*E\d{1,4}|T\d{1,2}\s*E\d{1,4}|0*\d{1,2}x\d{1,4}|(?:EP\.?|EPIS[ÓO]DIO|CAP\.?|CAP[ÍI]TULO)\s*\d+|TEMPORADA\s*\d+).*$", "", titulo, flags=re.I).strip() or titulo
    nome_serie = limpar_titulo(nome_bruto, "serie")
    t_pad = f"{num_temp:02d}"
    e_pad = f"{num_ep:02d}" if num_ep != 9999 else ""
    etiqueta = f"T{t_pad} E{e_pad}" if e_pad else f"T{t_pad}"
    return nome_serie, num_temp, num_ep, etiqueta


def baixar_m3u(url: str) -> str:
    headers = {"User-Agent": M3U_USER_AGENT, "Accept": "*/*"}
    if M3U_REFERER:
        headers["Referer"] = M3U_REFERER
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def obter_texto_m3u() -> str:
    for u in (M3U_ORIGINAL_URL, M3U_RESERVA_URL):
        if not u:
            continue
        try:
            print(f"Baixando fonte: {u[:60]}...")
            return baixar_m3u(u)
        except Exception as e:
            print(f"Falha ao baixar {u[:40]}: {e}")
    if LOCAL_FALLBACK.exists():
        print(f"Usando fallback local: {LOCAL_FALLBACK}")
        return LOCAL_FALLBACK.read_text(encoding="utf-8", errors="ignore")
    raise RuntimeError("Nenhuma fonte M3U disponível.")


def main():
    texto = obter_texto_m3u()

    # Limpa saída anterior
    if SAIDA_DIR.exists():
        shutil.rmtree(SAIDA_DIR)
    (SAIDA_DIR / "streams").mkdir(parents=True, exist_ok=True)
    (SAIDA_DIR / "filmes").mkdir(parents=True, exist_ok=True)
    (SAIDA_DIR / "series").mkdir(parents=True, exist_ok=True)

    # Estruturas
    grupos_streams = {}
    grupos_filmes = {}
    grupos_series = {}
    busca_idx = []

    info_atual = ""
    for raw_line in texto.splitlines():
        linha = raw_line.strip()
        if not linha:
            continue
        if linha.startswith("#EXTINF:"):
            info_atual = linha
            continue
        if linha.startswith("#") or not info_atual:
            continue

        stream_url = linha
        url_l = stream_url.lower()
        idx_v = info_atual.rfind(",")
        titulo_bruto = info_atual[idx_v + 1:].strip() if idx_v != -1 else "Item"
        grupo_orig = extrair_attr(info_atual, "group-title") or "Geral"

        if eh_bloqueado(grupo_orig, titulo_bruto, url_l):
            info_atual = ""
            continue

        logo = otimizar_logo(extrair_attr(info_atual, "tvg-logo"))
        tvg_id = extrair_attr(info_atual, "tvg-id").replace('"', "'")
        g_slug = slugify(grupo_orig)
        g_nome = formatar_nome_grupo(grupo_orig)

        if "/series/" in url_l or grupo_orig.lower().startswith(("series", "séries", "novelas", "doramas", "animes")):
            nome_serie, num_temp, num_ep, etiqueta = extrair_dados_serie(titulo_bruto)
            s_slug = slugify(nome_serie)
            gs = grupos_series.setdefault(g_slug, {"grupoOriginal": grupo_orig, "nomeBonito": g_nome, "slug": g_slug, "logo": logo, "series": {}})
            if not gs["logo"] and logo:
                gs["logo"] = logo
            s_obj = gs["series"].setdefault(s_slug, {"nomeSerie": nome_serie, "slug": s_slug, "logo": logo, "temporadas": {}})
            if not s_obj["logo"] and logo:
                s_obj["logo"] = logo
            eps = s_obj["temporadas"].setdefault(num_temp, [])
            eps.append((num_ep, titulo_bruto, etiqueta, logo, stream_url))
            if len(busca_idx) < 8000 and num_ep == 1 and num_temp == 1:
                busca_idx.append({"t": "series", "n": nome_serie, "g": g_nome, "gs": g_slug, "ss": s_slug, "l": logo})

        elif "/movie/" in url_l or url_l.endswith((".mp4", ".mkv", ".avi", ".mov")) or grupo_orig.lower().startswith(("filmes", "cinema", "lançamentos")):
            titulo = limpar_titulo(titulo_bruto, "filme")
            gf = grupos_filmes.setdefault(g_slug, {"grupoOriginal": grupo_orig, "nomeBonito": g_nome, "slug": g_slug, "logo": logo, "itens": []})
            if not gf["logo"] and logo:
                gf["logo"] = logo
            gf["itens"].append((titulo, logo, g_nome, stream_url))
            if len(busca_idx) < 8000:
                busca_idx.append({"t": "filmes", "n": titulo, "g": g_nome, "gs": g_slug, "l": logo, "u": stream_url})

        else:
            titulo = limpar_titulo(titulo_bruto, "canal")
            gc = grupos_streams.setdefault(g_slug, {"grupoOriginal": grupo_orig, "nomeBonito": g_nome, "slug": g_slug, "logo": logo, "itens": []})
            if not gc["logo"] and logo:
                gc["logo"] = logo
            gc["itens"].append((titulo, logo, tvg_id, g_nome, stream_url))
            if len(busca_idx) < 8000:
                busca_idx.append({"t": "streams", "n": titulo, "g": g_nome, "gs": g_slug, "l": logo, "u": stream_url})

        info_atual = ""

    # Salva Streams
    index_streams = []
    for g_slug, g in grupos_streams.items():
        linhas = ["#EXTM3U cache=5000"]
        for titulo, logo, tvg_id, g_nome, url_s in g["itens"]:
            attr_id = f' tvg-id="{tvg_id}"' if tvg_id else ""
            attr_logo = f' tvg-logo="{logo}"' if logo else ""
            linhas.append(f'#EXTINF:-1{attr_id}{attr_logo} group-title="{g_nome}",{titulo}')
            linhas.append(url_s)
        (SAIDA_DIR / "streams" / f"{g_slug}.m3u").write_text("\n".join(linhas), encoding="utf-8")
        index_streams.append({"slug": g_slug, "grupoOriginal": g["grupoOriginal"], "nomeBonito": g["nomeBonito"], "logo": g["logo"], "qtd": len(g["itens"])})
    (SAIDA_DIR / "index_streams.json").write_text(json.dumps(index_streams, ensure_ascii=False), encoding="utf-8")

    # Salva Filmes
    index_filmes = []
    for g_slug, g in grupos_filmes.items():
        linhas = ["#EXTM3U cache=5000"]
        for titulo, logo, g_nome, url_s in g["itens"]:
            attr_logo = f' tvg-logo="{logo}"' if logo else ""
            linhas.append(f'#EXTINF:-1{attr_logo} group-title="{g_nome}",{titulo}')
            linhas.append(url_s)
        (SAIDA_DIR / "filmes" / f"{g_slug}.m3u").write_text("\n".join(linhas), encoding="utf-8")
        index_filmes.append({"slug": g_slug, "grupoOriginal": g["grupoOriginal"], "nomeBonito": g["nomeBonito"], "logo": g["logo"], "qtd": len(g["itens"])})
    (SAIDA_DIR / "index_filmes.json").write_text(json.dumps(index_filmes, ensure_ascii=False), encoding="utf-8")

    # Salva Séries
    index_series = []
    for g_slug, g in grupos_series.items():
        g_dir = SAIDA_DIR / "series" / g_slug
        g_dir.mkdir(parents=True, exist_ok=True)
        lista_series = []
        for s_slug, s in g["series"].items():
            s_dir = g_dir / s_slug
            s_dir.mkdir(parents=True, exist_ok=True)
            temps_meta = []
            for num_temp in sorted(s["temporadas"].keys()):
                eps = sorted(s["temporadas"][num_temp], key=lambda x: (x[0], x[1]))
                linhas = ["#EXTM3U cache=5000"]
                for num_ep, t_orig, etiq, logo, url_s in eps:
                    attr_logo = f' tvg-logo="{logo}"' if logo else ""
                    linhas.append(f'#EXTINF:-1{attr_logo} group-title="{s["nomeSerie"]} • T{num_temp:02d}",{etiq} - {t_orig}')
                    linhas.append(url_s)
                (s_dir / f"t{num_temp}.m3u").write_text("\n".join(linhas), encoding="utf-8")
                temps_meta.append({"num": num_temp, "qtd": len(eps), "arquivo": f"t{num_temp}.m3u"})
            (s_dir / "index.json").write_text(json.dumps({"nomeSerie": s["nomeSerie"], "logo": s["logo"], "temporadas": temps_meta}, ensure_ascii=False), encoding="utf-8")
            lista_series.append({"slug": s_slug, "nomeSerie": s["nomeSerie"], "logo": s["logo"]})
        (g_dir / "index.json").write_text(json.dumps(lista_series, ensure_ascii=False), encoding="utf-8")
        index_series.append({"slug": g_slug, "grupoOriginal": g["grupoOriginal"], "nomeBonito": g["nomeBonito"], "logo": g["logo"], "qtd": len(lista_series)})
    (SAIDA_DIR / "index_series.json").write_text(json.dumps(index_series, ensure_ascii=False), encoding="utf-8")

    # Índice de busca e manifest
    (SAIDA_DIR / "busca.json").write_text(json.dumps(busca_idx, ensure_ascii=False), encoding="utf-8")
    manifest = {
        "versao": datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S"),
        "streams_grupos": len(index_streams),
        "filmes_grupos": len(index_filmes),
        "series_grupos": len(index_series),
    }
    (SAIDA_DIR / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    # Arquivo _headers para Cloudflare Pages (CORS + cache)
    HEADERS_PATH.write_text(
        "/*\n"
        "  Access-Control-Allow-Origin: *\n"
        "  Cache-Control: public, max-age=3600\n\n"
        "/ssiptv/*.json\n"
        "  Content-Type: application/json; charset=utf-8\n\n"
        "/ssiptv/*.m3u\n"
        "  Content-Type: audio/x-mpegurl; charset=utf-8\n",
        encoding="utf-8"
    )
    print("Particionamento concluído:", manifest)


if __name__ == "__main__":
    main()
