import json
import os
import re
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

PADRAO_EPISODIO = re.compile(
    r"(?:\b[sS]\d{1,2}\s*[eE]\d{1,2}\b|\b\d{1,2}x\d{1,2}\b|\btemporada\s*\d+\b|\bep\.?\s*\d+\b)",
    re.IGNORECASE,
)
PADRAO_EXTINF = re.compile(r'([a-zA-Z0-9_-]+)="([^"]*)"')
PADRAO_LIMPA_QUALIDADE = re.compile(
    r"\s*\b(4k|uhd|fhd|hd|sd|h\.?265|hevc|1080p?|720p?|480p?|alt|backup|op[cç][aã]o\s*\d+)\b\s*",
    re.IGNORECASE,
)


def slugify(texto: str) -> str:
    norm = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode("ascii")
    norm = re.sub(r"[^a-zA-Z0-9]+", "-", norm.lower()).strip("-")
    return norm or "outros"


def bucket_letra(titulo: str) -> str:
    norm = unicodedata.normalize("NFKD", (titulo or "").strip()).encode("ascii", "ignore").decode("ascii")
    match = re.search(r"[A-Za-z]", norm)
    if not match:
        return "0-9"
    letra = match.group(0).upper()
    return letra if "A" <= letra <= "Z" else "0-9"


def detectar_qualidade(nome: str, url: str) -> str:
    texto = f"{nome} {url}".lower()
    if "4k" in texto or "uhd" in texto or "2160" in texto:
        return "4K"
    if "fhd" in texto or "1080" in texto:
        return "FHD"
    if "hd" in texto or "720" in texto:
        return "HD"
    if "sd" in texto or "480" in texto:
        return "SD"
    return "Principal"


def carregar_fontes_extras(caminho_txt: str = "data/listas_extras.txt") -> list[str]:
    urls: list[str] = []
    raw_secret = os.getenv("LISTAS_EXTRAS_URLS", "")
    for parte in raw_secret.replace(",", "\n").splitlines():
        u = parte.strip()
        if u and not u.startswith("#"):
            urls.append(u)

    arquivo = Path(caminho_txt)
    if arquivo.exists():
        for linha in arquivo.read_text(encoding="utf-8").splitlines():
            u = linha.strip()
            if u and not u.startswith("#"):
                urls.append(u)

    return list(dict.fromkeys(urls))


def mascarar_url(url: str) -> str:
    return re.sub(r"(username|password)=[^&]+", r"\1=***", url)


def baixar_m3u(url: str, timeout: int = 20, user_agent: str = "", referer: str = "") -> str:
    headers: dict[str, str] = {}
    if user_agent:
        headers["User-Agent"] = user_agent
    if referer:
        headers["Referer"] = referer

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
        return raw.decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        print(f"[AVISO] Falha ao baixar {mascarar_url(url)}: {exc}")
        return ""


def parsear_m3u(conteudo: str, origem: str = "principal") -> list[dict[str, Any]]:
    itens: list[dict[str, Any]] = []
    pendente_extinf: dict[str, str] | None = None
    referer_atual = ""
    agente_atual = ""

    for linha_raw in conteudo.splitlines():
        linha = linha_raw.strip()
        if not linha:
            continue

        if linha.startswith("#EXTINF:"):
            attrs = dict(PADRAO_EXTINF.findall(linha))
            nome = linha.split(",", 1)[1].strip() if "," in linha else attrs.get("tvg-name", "Sem nome")
            pendente_extinf = {
                "nome": nome,
                "logo": attrs.get("tvg-logo", ""),
                "categoria": attrs.get("group-title", "Outros") or "Outros",
                "tvg_id": attrs.get("tvg-id", ""),
            }
            referer_atual = ""
            agente_atual = ""
            continue

        if linha.startswith("#EXTVLCOPT:http-referrer="):
            referer_atual = linha.split("=", 1)[1].strip()
            continue

        if linha.startswith("#EXTVLCOPT:http-user-agent="):
            agente_atual = linha.split("=", 1)[1].strip()
            continue

        if linha.startswith("#"):
            continue

        if pendente_extinf is not None:
            itens.append({
                "nome": pendente_extinf["nome"],
                "logo": pendente_extinf["logo"],
                "categoria": pendente_extinf["categoria"],
                "tvg_id": pendente_extinf["tvg_id"],
                "url": linha,
                "referer": referer_atual,
                "agente": agente_atual,
                "origem": origem,
            })
            pendente_extinf = None

    return itens


def classificar_item(item: dict[str, Any]) -> str:
    grupo = (item.get("categoria") or "").lower()
    nome = (item.get("nome") or "").lower()
    url = (item.get("url") or "").lower()

    if "/series/" in url or "serie" in grupo or "série" in grupo or "novela" in grupo or PADRAO_EPISODIO.search(nome):
        return "series"
    if "/movie/" in url or "filme" in grupo or "cinema" in grupo or "lancamento" in grupo or "lançamento" in grupo:
        return "filmes"
    return "canais"


def adaptar_canais_json(entradas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    canais: dict[str, dict[str, Any]] = {}

    for item in entradas:
        nome = (item.get("nome") or "").strip()
        url = (item.get("url") or "").strip()
        if not nome or not url:
            continue

        nome_base = PADRAO_LIMPA_QUALIDADE.sub(" ", nome)
        nome_base = re.sub(r"\s{2,}", " ", nome_base).strip(" -|") or nome
        canal_id = slugify(nome_base)

        fonte = {
            "url": url,
            "nome": detectar_qualidade(nome, url),
            "referer": item.get("referer", ""),
            "agente": item.get("agente", ""),
            "chave": "",
            "latencia_ms": 0.0,
            "ativo": True,
        }

        if canal_id not in canais:
            canais[canal_id] = {
                "id": canal_id,
                "nome": nome_base,
                "logo": item.get("logo", ""),
                "categoria": item.get("categoria", "Outros"),
                "fontes": [fonte],
            }
        else:
            if not canais[canal_id]["logo"] and item.get("logo"):
                canais[canal_id]["logo"] = item["logo"]
            if canais[canal_id]["categoria"] in ("", "Outros") and item.get("categoria"):
                canais[canal_id]["categoria"] = item["categoria"]
            urls_existentes = {f["url"] for f in canais[canal_id]["fontes"]}
            if url not in urls_existentes:
                canais[canal_id]["fontes"].append(fonte)

    return list(canais.values())


def particionar_vod(
    itens: list[dict[str, Any]],
    pasta_destino: Path,
    modo: str = "categoria_letra",
    max_itens_por_arquivo: int = 1500,
) -> dict[str, Any]:
    pasta_destino.mkdir(parents=True, exist_ok=True)
    buckets: dict[str, list[dict[str, Any]]] = {}

    for item in itens:
        cat_slug = slugify(item.get("categoria") or "Outros")
        letra = bucket_letra(item.get("nome") or "")
        chave = letra if modo == "letra" else f"{cat_slug}_{letra.lower()}"
        buckets.setdefault(chave, []).append(item)

    particoes: list[dict[str, Any]] = []
    for chave, grupo_itens in sorted(buckets.items()):
        # Se um bucket ainda ficar grande, divide em partes numeradas
        for idx in range(0, len(grupo_itens), max_itens_por_arquivo):
            fatia = grupo_itens[idx : idx + max_itens_por_arquivo]
            sufixo = "" if idx == 0 else f"_p{(idx // max_itens_por_arquivo) + 1}"
            nome_arquivo = f"{chave}{sufixo}.json"
            (pasta_destino / nome_arquivo).write_text(
                json.dumps(fatia, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8",
            )
            particoes.append({
                "chave": f"{chave}{sufixo}",
                "arquivo": nome_arquivo,
                "quantidade": len(fatia),
            })

    manifesto = {
        "modo": modo,
        "total_itens": len(itens),
        "particoes": particoes,
    }
    (pasta_destino / "manifest.json").write_text(
        json.dumps(manifesto, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return manifesto


def gerar_m3u_canais(canais: list[dict[str, Any]], destino: Path) -> None:
    linhas = ["#EXTM3U"]
    for canal in canais:
        fontes_ativas = [
            (i, f) for i, f in enumerate(canal.get("fontes", []))
            if f.get("ativo", True) and f.get("url")
        ]
        if not fontes_ativas:
            continue
        fontes_ativas.sort(key=lambda pair: (
            pair[1].get("latencia_ms") if (pair[1].get("latencia_ms") or 0) > 0 else 999999,
            pair[0],
        ))
        for ordem, fonte in fontes_ativas:
            rotulo = fonte.get("nome") or f"Fonte {ordem + 1}"
            titulo = canal["nome"] if ordem == 0 else f"{canal['nome']} ({rotulo})"
            linhas.append(
                f'#EXTINF:-1 tvg-id="{canal["id"]}" tvg-name="{canal["nome"]}" '
                f'tvg-logo="{canal.get("logo", "")}" group-title="{canal.get("categoria", "Outros")}",{titulo}'
            )
            if fonte.get("referer"):
                linhas.append(f"#EXTVLCOPT:http-referrer={fonte['referer']}")
            if fonte.get("agente"):
                linhas.append(f"#EXTVLCOPT:http-user-agent={fonte['agente']}")
            linhas.append(fonte["url"])

    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text("\n".join(linhas) + "\n", encoding="utf-8")


def main() -> None:
    out_dir = Path(os.getenv("OUT_DIR", "dist-pages"))
    modo_particao = os.getenv("VOD_PARTICAO_MODO", "categoria_letra")  # "categoria_letra" ou "letra"
    ua = os.getenv("M3U_USER_AGENT", "")
    ref = os.getenv("M3U_REFERER", "")

    entradas: list[dict[str, Any]] = []

    fonte_principal = os.getenv("M3U_FONTE_URL", "").strip()
    fonte_reserva = os.getenv("M3U_RESERVA_URL", "").strip()
    if fonte_principal:
        txt = baixar_m3u(fonte_principal, user_agent=ua, referer=ref)
        if not txt and fonte_reserva:
            txt = baixar_m3u(fonte_reserva, user_agent=ua, referer=ref)
        entradas.extend(parsear_m3u(txt, origem="principal"))

    for extra_url in carregar_fontes_extras():
        txt = baixar_m3u(extra_url, user_agent=ua, referer=ref)
        entradas.extend(parsear_m3u(txt, origem="extra"))

    # Fallback local se nenhuma URL retornou conteúdo
    local_m3u = Path("listas/entrada.m3u")
    if not entradas and local_m3u.exists():
        entradas.extend(parsear_m3u(local_m3u.read_text(encoding="utf-8", errors="replace"), origem="local"))

    canais_raw, filmes_raw, series_raw = [], [], []
    for item in entradas:
        tipo = classificar_item(item)
        if tipo == "series":
            series_raw.append(item)
        elif tipo == "filmes":
            filmes_raw.append(item)
        else:
            canais_raw.append(item)

    canais_json = adaptar_canais_json(canais_raw)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. JSON de canais ao vivo + M3U enxuto para SS IPTV
    (out_dir / "canais.json").write_text(
        json.dumps(canais_json, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    gerar_m3u_canais(canais_json, out_dir / "lista_ssiptv.m3u")

    # 2 e 3. JSONs particionados de VOD (filmes e séries)
    manifest_filmes = particionar_vod(filmes_raw, out_dir / "vod" / "filmes", modo=modo_particao)
    manifest_series = particionar_vod(series_raw, out_dir / "vod" / "series", modo=modo_particao)

    # Resumo unificado opcional para diagnóstico
    (out_dir / "catalogos_resumo.json").write_text(
        json.dumps({
            "canais": len(canais_json),
            "filmes_total": manifest_filmes["total_itens"],
            "filmes_particoes": len(manifest_filmes["particoes"]),
            "series_total": manifest_series["total_itens"],
            "series_particoes": len(manifest_series["particoes"]),
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Canais: {len(canais_json)} | Filmes: {len(filmes_raw)} | Séries: {len(series_raw)}")


if __name__ == "__main__":
    main()
