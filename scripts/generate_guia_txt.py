import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CANAIS_PATH = ROOT / "data" / "canais.json"
GUIA_PATH = ROOT / "guia.txt"


def main() -> None:
    if not CANAIS_PATH.exists():
        print("[AVISO] data/canais.json não encontrado. Pulando guia.txt.")
        return

    raw = CANAIS_PATH.read_text(encoding="utf-8", errors="ignore").strip()
    if not raw:
        print("[AVISO] data/canais.json está vazio. Pulando guia.txt.")
        return

    try:
        canais = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(f"[AVISO] data/canais.json inválido ({exc}). Pulando guia.txt.")
        return

    if not isinstance(canais, list) or not canais:
        print("[AVISO] data/canais.json sem canais. Pulando guia.txt.")
        return

    grupos = defaultdict(list)
    for c in canais:
        if not isinstance(c, dict):
            continue
        grupos[c.get("grupo", "Geral")].append(c.get("nome", "Sem nome"))

    linhas = ["# GUIA DE CANAIS"]
    for grupo in sorted(grupos.keys()):
        linhas.append(f"\n[{grupo}]")
        for nome in sorted(set(grupos[grupo])):
            linhas.append(f"- {nome}")

    tmp = GUIA_PATH.with_suffix(".txt.tmp")
    tmp.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    tmp.replace(GUIA_PATH)
    print(f"[OK] guia.txt atualizado com {len(canais)} canais em {len(grupos)} grupos.")


if __name__ == "__main__":
    main()
