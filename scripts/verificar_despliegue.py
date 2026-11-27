import subprocess
import sys
from pathlib import Path


if __name__ == "__main__":
    raiz = Path(__file__).resolve().parent.parent
    for comando in ("makemigrations --check --dry-run", "check"):
        subprocess.run([sys.executable, str(raiz / "manage.py"), *comando.split()], cwd=raiz, check=True)
