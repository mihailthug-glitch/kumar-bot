"""Small, server-owned brigade emblems. No user image uploads or external assets."""
from __future__ import annotations

EMBLEMS = {
    "obsidian": ("Ворон", "🦅", "violet"),
    "crown": ("Корона", "👑", "gold"),
    "wolf": ("Волк", "🐺", "steel"),
    "dragon": ("Дракон", "🐉", "jade"),
    "flame": ("Пламя", "🔥", "red"),
    "bolt": ("Молния", "⚡", "gold"),
    "moon": ("Луна", "🌙", "violet"),
    "diamond": ("Алмаз", "💎", "blue"),
    "shield": ("Щит", "🛡️", "steel"),
    "tiger": ("Тигр", "🐯", "red"),
    "star": ("Звезда", "✦", "blue"),
    "phoenix": ("Феникс", "🪽", "jade"),
}

def choices():
    return [{"id":k,"label":v[0],"emoji":v[1],"tone":v[2]} for k,v in EMBLEMS.items()]

def badge(clan):
    if not isinstance(clan,dict):
        return None
    key=clan.get("brand_emblem")
    if isinstance(key,str) and key in EMBLEMS:
        label,emoji,tone=EMBLEMS[key]
    else:
        key,label,emoji,tone="legacy","Бригада",str(clan.get("emoji") or "🏴")[:8],"steel"
    return {"id":key,"label":label,"emoji":emoji,"tone":tone,"name":str(clan.get("name") or "Бригада")[:32]}

def description(clan):
    return str(clan.get("description") or "")[:160] if isinstance(clan,dict) else ""

def member_badge(root,uid,econ):
    cid=econ.get("clan_id")
    clan=root.get("clans",{}).get(cid) if cid else None
    return badge(clan) if isinstance(clan,dict) and int(uid) in clan.get("members",[]) else None

def update(clan,uid,emblem,desc):
    if not isinstance(clan,dict) or clan.get("owner_id")!=uid or uid not in clan.get("members",[]):
        raise ValueError("Оформление меняет только босс своей бригады.")
    if not isinstance(emblem,str) or emblem not in EMBLEMS:
        raise ValueError("Выбери фирменную эмблему.")
    if not isinstance(desc,str) or len(desc.strip())>160:
        raise ValueError("Описание — не больше 160 символов.")
    # Only printable text; the UI still escapes it before interpolation.
    clean=" ".join(desc.split())
    clan["brand_emblem"]=emblem
    clan["emoji"]=EMBLEMS[emblem][1]  # legacy brigade menus stay in sync
    clan["description"]=clean
    return badge(clan)
