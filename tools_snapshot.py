"""Обновить сохранённый снимок тем: python tools_snapshot.py сырые_данные.json (их отдаёт fetchRaw из wiki.js)."""
import json
import sys

from quizfactory import sources

raw = json.load(open(sys.argv[1], encoding="utf-8"))
data = sources.build_topics(raw)
keep = {k: data[k] for k in ("date", "checked", "topics")}
sources.SAMPLE_FILE.write_text(json.dumps(keep, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
print(data["date"], "страниц:", data["checked"], "тем:", len(data["topics"]))
