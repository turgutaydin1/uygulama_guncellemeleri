"""Çeviri parçasını dil dosyasına ekler: python tools/ekle.py en < parca.json"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tools.ceviri import keys, save, table  # noqa: E402

code = sys.argv[1]
piece = json.load(sys.stdin)
wanted, data = set(keys()), table(code)
unknown = [k for k in piece if k not in wanted]
data.update({k: v for k, v in piece.items() if k in wanted})
save(code, data)
print(f"{code}: +{len(piece) - len(unknown)} eklendi, toplam {len(data)}", f"| TANINMAYAN {unknown[:3]}" if unknown else "")
