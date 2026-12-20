import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "*/*",
}


def escrever_atomico(caminho: Path, conteudo: str) -> None:
    tmp = caminho.with_suffix(caminho.suffix + ".tmp")
    tmp.write_text(conteudo, encoding="utf-8")
    tmp.replace(caminho)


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

    # Deduplica preservando a ordem
    return list(dict.fromkeys(urls))


def baixar_m3u(url: str, timeout: int = 25) -> str | None:
    try:
        resp = requests.get(url, headers=HEADERS, timeout=timeout)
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
            itens.append(
                {
                    "extinf": info_atual,
                    "url": linha,
                    "nome": nome,
                    "grupo": grupo_m.group(1) if grupo_m else "Geral",
                    "logo": logo_m.group(1) if logo_m else "",
                    "tvg_id": tvg_m.group(1) if tvg_m else "",
                }
            )
            info_atual = None
    return itens


def eh_vod(item: dict) -> bool:
    texto = f"{item['grupo']} {item['url']}".lower()
    if any(ext in texto for ext in (".mp4", ".mkv", ".avi", "/movie/", "/series/")):
        return True
    if any(k in texto for k in ("filme", "série", "serie", "novela", "anime", "vod")):
        return True
    return False


def gerar_m3u(itens: list[dict]) -> str:
    linhas = ["#EXTM3U"]
    for it in itens:
        linhas.append(it["extinf"])
        linhas.append(it["url"])
    return "\n".join(linhas) + "\n"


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

    todos_itens = []
    urls_vistas = set()

    for url in urls:
        conteudo = baixar_m3u(url)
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

    aovivo = [i for i in todos_itens if not eh_vod(i)]
    m3u_aovivo = gerar_m3u(aovivo)

    escrever_atomico(ROOT / "aovivo.m3u", m3u_aovivo)
    escrever_atomico(ROOT / "canais.m3u", m3u_aovivo)

    canais_json = [
        {
            "nome": i["nome"],
            "grupo": i["grupo"],
            "logo": i["logo"],
            "tvg_id": i["tvg_id"],
        }
        for i in aovivo
    ]
    escrever_atomico(DATA_DIR / "canais.json", json.dumps(canais_json, ensure_ascii=False, indent=2))
    escrever_atomico(ROOT / "epg-leve.json", json.dumps({"updated_at": datetime.now(timezone.utc).isoformat(), "canais": len(aovivo)}, ensure_ascii=False))
    escrever_atomico(ROOT / "eventos-extra.json", json.dumps([], ensure_ascii=False))

    versao_path = ROOT / "versao.json"
    versao = json.loads(versao_path.read_text(encoding="utf-8")) if versao_path.exists() else {}
    versao.update(
        {
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "modo_ultimo": modo,
            "aovivo_count": len(aovivo),
            "aovivo_sha256": hashlib.sha256(m3u_aovivo.encode("utf-8")).hexdigest()[:16],
        }
    )
    escrever_atomico(versao_path, json.dumps(versao, ensure_ascii=False, indent=2))
    print(f"[OK] {len(aovivo)} canais ao vivo salvos.")


if __name__ == "__main__":
    main()
