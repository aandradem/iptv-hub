import json
import re
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOGOS_DIR = ROOT / "logos"
OUT_ALIASES = ROOT / "data" / "logos_aliases.json"


def slug_ascii(nome: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode("ascii")
    limpo = re.sub(r"[^a-zA-Z0-9]+", "_", sem_acento.lower()).strip("_")
    limpo = re.sub(r"_+", "_", limpo)
    return limpo or "logo"


def main() -> None:
    if not LOGOS_DIR.exists():
        print("[AVISO] Pasta logos/ não encontrada.")
        return

    aliases = {}
    renomeados = 0

    for arq in sorted(LOGOS_DIR.iterdir()):
        if not arq.is_file() or arq.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
            continue

        ext = arq.suffix.lower()
        base_novo = slug_ascii(arq.stem)
        destino = LOGOS_DIR / f"{base_novo}{ext}"

        if destino != arq:
            contador = 2
            while destino.exists() and destino != arq:
                destino = LOGOS_DIR / f"{base_novo}_{contador}{ext}"
                contador += 1
            arq.rename(destino)
            renomeados += 1

        aliases[arq.name] = f"logos/{destino.name}"

    OUT_ALIASES.parent.mkdir(parents=True, exist_ok=True)
    OUT_ALIASES.write_text(json.dumps(aliases, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[OK] {renomeados} arquivo(s) renomeado(s). Mapa salvo em data/logos_aliases.json.")


if __name__ == "__main__":
    main()
