"""Local, private pre-migration snapshot. An incomplete write never becomes a backup."""
import json
import os
import tempfile

from kumar_os_core import ensure_os_fields


def migrate(global_data, memory_path):
    if global_data.get("os_schema_version", 0) >= 3:
        return
    records = global_data.get("economy", {})
    previous = {str(k): {f:v for f,v in e.items() if f.startswith("os_")}
                for k,e in records.items() if isinstance(e,dict) and str(k).isdigit()}
    if previous:
        destination = os.path.abspath(memory_path) + ".pre-os3.json"
        with tempfile.NamedTemporaryFile(mode="w", dir=os.path.dirname(destination),
                                         encoding="utf-8", delete=False) as tmp:
            try:
                json.dump({"schema":2, "profiles":previous}, tmp, ensure_ascii=False)
                tmp.flush()
                os.fsync(tmp.fileno())
                try:
                    os.link(tmp.name, destination)
                except FileExistsError:
                    pass
            finally:
                os.unlink(tmp.name)
    for uid, econ in records.items():
        if isinstance(econ,dict) and str(uid).isdigit():
            ensure_os_fields(econ, int(uid))
            econ["os_schema"] = 3
    global_data["os_schema_version"] = 3
