"""Idempotent KUMAR OS schema migration with a one-time pre-OS3 snapshot."""
import json,os,tempfile
from kumar_os_core import ensure_os_fields

def migrate(global_data,memory_path):
    version=int(global_data.get('os_schema_version',0) or 0)
    records=global_data.setdefault('economy',{})
    if version<3:
        previous={str(k):{f:v for f,v in e.items() if f.startswith('os_')} for k,e in records.items() if isinstance(e,dict) and str(k).isdigit()}
        if previous:
            destination=os.path.abspath(memory_path)+'.pre-os3.json'
            os.makedirs(os.path.dirname(destination) or '.',exist_ok=True)
            with tempfile.NamedTemporaryFile(mode='w',dir=os.path.dirname(destination) or '.',encoding='utf-8',delete=False) as tmp:
                try:
                    json.dump({'schema':2,'profiles':previous},tmp,ensure_ascii=False);tmp.flush();os.fsync(tmp.fileno())
                    try:os.link(tmp.name,destination)
                    except FileExistsError:pass
                finally:os.unlink(tmp.name)
    for uid,econ in records.items():
        if isinstance(econ,dict) and str(uid).isdigit():
            ensure_os_fields(econ,int(uid))
            from kumar_os_v4_state import ensure_v4_fields
            ensure_v4_fields(econ)
            econ['os_schema']=4
    global_data['os_schema_version']=4
    return len(records)

def migrate_user(econ,user_id=None):
    ensure_os_fields(econ,user_id)
    from kumar_os_v4_state import ensure_v4_fields
    return ensure_v4_fields(econ)
