import hashlib
import json
import os
import re
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CACHE_DIR = ROOT / ".cache" / "xtream"
VOD_DIR = ROOT / "vod"
FILMES_DIR = VOD_DIR / "filmes"
SERIES_DIR = VOD_DIR / "series"


def construir_headers() -> dict[str, str]:
    ua = os.getenv(
        "M3U_USER_AGENT",
        "IPTVSmartersPro/1.0 (Android 13; Mobile) okhttp/4.12.0",
    ).strip()
    headers = {
        "User-Agent": ua,
        "Accept": "application/x-mpegURL, application/vnd.apple.mpegurl, text/plain, */*",
        "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
        "Connection": "close",
    }
    referer = os.getenv("M3U_REFERER", "").strip()
    if referer:
        headers["Referer"] = referer
    return headers


def criar_sessao(max_retries: int) -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=max(0, max_retries),
        connect=max(0, max_retries),
        read=max(0, max_retries),
        backoff_factor=0.5,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


def escrever_atomico(caminho: Path, conteudo: str) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    tmp = caminho.with_suffix(caminho.suffix + ".tmp")
    tmp.write_text(conteudo, encoding="utf-8")
    tmp.replace(caminho)


def letra_inicial(titulo: str) -> str:
    limpo = unicodedata.normalize("NFKD", titulo).encode("ascii", "ignore").decode("ascii").strip()
    if limpo and limpo[0].isalpha():
        return limpo[0].upper()
    return "#"


def baixar_m3u_com_fallback() -> tuple[str | None, str]:
    timeout = max(3, int(os.getenv("HTTP_TIMEOUT", "10")))
    max_retries = max(0, int(os.getenv("MAX_RETRIES", "1")))
    headers = construir_headers()
    session = criar_sessao(max_retries)

    fontes = [
        ("M3U_FONTE_URL", os.getenv("M3U_FONTE_URL", "").strip()),
        ("M3U_RESERVA_URL", os.getenv("M3U_RESERVA_URL", "").strip()),
    ]

    for nome, url in fontes:
        if not url:
            continue
        try:
            resp = session.get(url, headers=headers, timeout=(timeout, timeout))
            if resp.status_code == 200 and "#EXTM3U" in resp.text[:600]:
                CACHE_DIR.mkdir(parents=True, exist_ok=True)
                escrever_atomico(CACHE_DIR / "ultimo_vod.m3u", resp.text)
                return resp.text, f"remoto:{nome}"
            print(f"[AVISO] {nome} retornou HTTP {resp.status_code}")
        except Exception as exc:
            print(f"[ERRO] {nome}: {exc}")

    # Fallback local em ordem de prioridade
    candidatos_locais = [
        DATA_DIR / "entrada_vod.m3u",
        CACHE_DIR / "ultimo_vod.m3u",
        ROOT / "completa.m3u",
        ROOT / "filmes.m3u",
        ROOT / "canais.m3u",
        ROOT / "aovivo.m3u",
    ]
    for arq in candidatos_locais:
        if arq.exists() and arq.stat().st_size > 0:
            txt = arq.read_text(encoding="utf-8", errors="ignore")
            if "#EXTM3U" in txt[:600]:
                return txt, f"local:{arq.relative_to(ROOT)}"

    return None, "nenhum"


def parse_m3u(texto: str) -> list[dict]:
    itens = []
    info = None
    urls_vistas = set()

    for linha in texto.splitlines():
        linha = linha.strip()
        if not linha:
            continue
        if linha.startswith("#EXTINF"):
            info = linha
        elif not linha.startswith("#") and info:
            if linha in urls_vistas:
                info = None
                continue
            urls_vistas.add(linha)
            nome = info.split(",")[-1].strip()
            grupo_m = re.search(r'group-title="([^"]*)"', info)
            logo_m = re.search(r'tvg-logo="([^"]*)"', info)
            itens.append(
                {
                    "extinf": info,
                    "url": linha,
                    "nome": nome,
                    "grupo": grupo_m.group(1) if grupo_m else "Geral",
                    "logo": logo_m.group(1) if logo_m else "",
                }
            )
            info = None
    return itens


def eh_serie(item: dict) -> bool:
    txt = f"{item['nome']} {item['grupo']} {item['url']}".lower()
    return bool(
        re.search(r"s\d{1,2}\s*e\d{1,2}|\bt\d{1,2}\s*e\d{1,2}\b|/series/", txt)
        or any(k in txt for k in ("série", "serie", "temporada", "novela", "anime"))
    )


def eh_filme(item: dict) -> bool:
    txt = f"{item['grupo']} {item['url']}".lower()
    return (not eh_serie(item)) and (
        any(ext in txt for ext in (".mp4", ".mkv", ".avi", "/movie/"))
        or "filme" in txt
    )


def main() -> None:
    conteudo, origem = baixar_m3u_com_fallback()
    if not conteudo:
        print("[FALLBACK] Nenhuma fonte VOD remota ou local disponível. Mantendo arquivos anteriores.")
        return

    print(f"[INFO] Origem VOD utilizada: {origem}")
    itens = parse_m3u(conteudo)
    filmes = [i for i in itens if eh_filme(i)]
    series = [i for i in itens if eh_serie(i)]

    m3u_completa = "#EXTM3U\n" + "\n".join(f"{i['extinf']}\n{i['url']}" for i in itens) + "\n"
    m3u_filmes = "#EXTM3U\n" + "\n".join(f"{i['extinf']}\n{i['url']}" for i in filmes) + "\n"
    escrever_atomico(ROOT / "completa.m3u", m3u_completa)
    escrever_atomico(ROOT / "filmes.m3u", m3u_filmes)

    filmes_por_letra = defaultdict(list)
    for f in filmes:
        filmes_por_letra[letra_inicial(f["nome"])].append(f"{f['nome']}|{f['grupo']}|{f['url']}|{f['logo']}")

    series_por_letra = defaultdict(list)
    for s in series:
        series_por_letra[letra_inicial(s["nome"])].append(f"{s['nome']}|{s['grupo']}|{s['url']}|{s['logo']}")

    for letra, linhas in filmes_por_letra.items():
        escrever_atomico(FILMES_DIR / f"filmes-{letra}.txt", "\n".join(linhas) + "\n")

    for letra, linhas in series_por_letra.items():
        escrever_atomico(SERIES_DIR / f"series-{letra}.txt", "\n".join(linhas) + "\n")

    busca_linhas = [f"F|{i['nome']}|{i['grupo']}" for i in filmes] + [f"S|{i['nome']}|{i['grupo']}" for i in series]
    indice = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "origem": origem,
        "filmes": len(filmes),
        "series": len(series),
        "letras_filmes": sorted(filmes_por_letra.keys()),
        "letras_series": sorted(series_por_letra.keys()),
    }

    escrever_atomico(VOD_DIR / "indice.txt", json.dumps(indice, ensure_ascii=False, indent=2))
    escrever_atomico(VOD_DIR / "busca.txt", "\n".join(busca_linhas) + "\n")
    escrever_atomico(VOD_DIR / "destaques.txt", "\n".join(busca_linhas[:50]) + "\n")
    escrever_atomico(ROOT / "epg.json", json.dumps({"updated_at": indice["updated_at"], "total_itens": len(itens)}, ensure_ascii=False))

    versao_path = ROOT / "versao.json"
    versao = json.loads(versao_path.read_text(encoding="utf-8")) if versao_path.exists() else {}
    versao.update(
        {
            "vod_updated_at": indice["updated_at"],
            "vod_origem": origem,
            "filmes_count": len(filmes),
            "series_count": len(series),
            "completa_sha256": hashlib.sha256(m3u_completa.encode("utf-8")).hexdigest()[:16],
        }
    )
    escrever_atomico(versao_path, json.dumps(versao, ensure_ascii=False, indent=2))
    print(f"[OK] VOD gerado ({origem}): {len(filmes)} filmes, {len(series)} séries.")


if __name__ == "__main__":
    main()
