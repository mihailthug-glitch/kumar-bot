"""Daily, server-authoritative codebreaker mini-game for Kumar OS."""
from __future__ import annotations
from datetime import datetime, timezone
import secrets, time

def _day(now): return datetime.fromtimestamp(float(now), timezone.utc).strftime("%Y-%m-%d")

def snapshot(econ, now=None):
    now=time.time() if now is None else float(now)
    state=econ.setdefault("os_arena", {})
    if state.get("day") != _day(now):
        return {"day":_day(now),"played":False,"active":False,"attempts_left":6,"status":"ready","reward":0}
    return {"day":state.get("day"),"played":bool(state.get("played")),"active":bool(state.get("active")),"attempts_left":int(state.get("attempts_left",0)),"status":str(state.get("status","idle")),"reward":int(state.get("reward",0))}

def start(econ, now=None):
    now=time.time() if now is None else float(now)
    state=econ.setdefault("os_arena", {})
    day=_day(now)
    if state.get("day") != day:
        state.update({"day":day,"played":False,"active":False,"code":"","attempts_left":0,"status":"ready","reward":0})
    if state.get("played"):
        raise ValueError("Сегодня ты уже проходил испытание. Новое появится после ежедневного обновления.")
    state.update({"played":True,"active":True,"code":f"{secrets.randbelow(10000):04d}","attempts_left":6,"status":"active","reward":0})
    return snapshot(econ,now)

def guess(econ, code, now=None):
    from collections import Counter
    from kumar_tx import credit
    from kumar_os_v4_state import record_event
    now=time.time() if now is None else float(now)
    state=econ.setdefault("os_arena", {})
    if state.get("day") != _day(now) or not state.get("active"):
        raise ValueError("Сначала начни новое испытание в Кибер-арене.")
    value=str(code or "")
    if len(value)!=4 or not value.isdigit(): raise ValueError("Введи ровно 4 цифры.")
    secret=str(state.get("code", "")).zfill(4)
    exact=sum(a==b for a,b in zip(secret,value))
    common=sum((Counter(secret)&Counter(value)).values())
    misplaced=max(0,common-exact)
    state["attempts_left"]=max(0,int(state.get("attempts_left",0))-1)
    if exact==4:
        reward=100_000
        credit(econ,reward,reason="KUMAR OS Cyber Arena win")
        state.update({"active":False,"status":"won","reward":reward,"code":""})
        record_event(econ,"arena_win")
        return {"won":True,"message":f"Шифр взломан! Ты выиграл {reward} напасов.","arena":snapshot(econ,now)}
    if state["attempts_left"]<=0:
        state.update({"active":False,"status":"failed","code":""})
        record_event(econ,"arena_failed")
        return {"won":False,"message":f"Попытки закончились. Совпало на местах: {exact}; верных цифр в другом месте: {misplaced}. Попробуй завтра.","arena":snapshot(econ,now)}
    return {"won":False,"message":f"Пока мимо. На своих местах: {exact}; верных цифр не на своих местах: {misplaced}. Осталось попыток: {state['attempts_left']}.","arena":snapshot(econ,now)}
