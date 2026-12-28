"""Ejecuta las pruebas unitarias con cobertura y exige el mínimo de métodos cubiertos.

Uso: python -m tests.cobertura
"""
import json
import subprocess
import sys
from pathlib import Path

MINIMO = 60


def coverage(*args):
    subprocess.run([sys.executable, "-m", "coverage", *args], check=True)


def main():
    coverage("run", "-m", "pytest", "-q")
    coverage("report")
    coverage("html", "-q")
    coverage("json", "-q", "-o", "coverage.json")
    datos = json.loads(Path("coverage.json").read_text(encoding="utf-8"))

    print(f"\n{'Módulo':<28}{'Métodos':>10}{'%':>8}")
    cubiertos = total = 0
    for ruta, archivo in sorted(datos["files"].items()):
        # La entrada "" agrupa el código de módulo, que no pertenece a ningún método.
        metodos = [f for nombre, f in archivo["functions"].items() if nombre and f["summary"]["num_statements"]]
        if not metodos:
            continue
        n = sum(f["summary"]["covered_lines"] > 0 for f in metodos)
        cubiertos, total = cubiertos + n, total + len(metodos)
        print(f"{ruta:<28}{f'{n}/{len(metodos)}':>10}{100 * n / len(metodos):>7.1f}%")

    porcentaje = 100 * cubiertos / total
    print(f"{'TOTAL':<28}{f'{cubiertos}/{total}':>10}{porcentaje:>7.1f}%")
    print("Informe HTML: htmlcov/index.html")
    if porcentaje < MINIMO:
        sys.exit(f"Cobertura de métodos inferior al {MINIMO}%")


if __name__ == "__main__":
    main()
