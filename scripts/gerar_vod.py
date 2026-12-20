import hashlib
import json
import os
import re
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
VOD_DIR = ROOT / "vod"
FILMES_DIR = VOD_DIR / "filmes"
SERIES_DIR = VOD_DIR / "series"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "*/*",
}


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


def baixar_primeira_valida() -> str | None:
    for var in ("M3U_FONTE_URL", "M3U_RESERVA_URL"):
        url = os.getenv(var, "").strip()
        if not url:
            continue
        try:
            resp = requests.get(url, headers=HEADERS, timeout=30)
            if resp.status_code == 200 and "#EXTM3U" in resp.text[:500]:
                return resp.text
            print(f"[AVISO] {var} retornou HTTP {resp.status_code}")
        except Exception as exc:
            print(f"[ERRO] {var}: {exc}")
    return None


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
    conteudo = baixar_primeira_valida()
    if not conteudo:
        print("[FALLBACK] Nenhuma fonte VOD respondeu. Mantendo arquivos anteriores.")
        return

    itens = parse_m3u(conteudo)
    filmes = [i for i in itens if eh_filme(i)]
    series = [i for i in itens if eh_serie(i)]

    # M3U completas
    m3u_completa = "#EXTM3U\n" + "\n".join(f"{i['extinf']}\n{i['url']}" for i in itens) + "\n"
    m3u_filmes = "#EXTM3U\n" + "\n".join(f"{i['extinf']}\n{i['url']}" for i in filmes) + "\n"
    escrever_atomico(ROOT / "completa.m3u", m3u_completa)
    escrever_atomico(ROOT / "filmes.m3u", m3u_filmes)

    # Shards leves por letra em vod/filmes/ e vod/series/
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

    # Arquivos de índice enxutos
    busca_linhas = [f"F|{i['nome']}|{i['grupo']}" for i in filmes] + [f"S|{i['nome']}|{i['grupo']}" for i in series]
    indice = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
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
            "filmes_count": len(filmes),
            "series_count": len(series),
            "completa_sha256": hashlib.sha256(m3u_completa.encode("utf-8")).hexdigest()[:16],
        }
    )
    escrever_atomico(versao_path, json.dumps(versao, ensure_ascii=False, indent=2))
    print(f"[OK] VOD gerado: {len(filmes)} filmes, {len(series)} séries.")


if __name__ == "__main__":
    main()
