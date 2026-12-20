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

    canais = json.loads(CANAIS_PATH.read_text(encoding="utf-8"))
    grupos = defaultdict(list)
    for c in canais:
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
