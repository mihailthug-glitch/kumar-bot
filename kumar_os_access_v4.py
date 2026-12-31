"""Shared server-side policy gates for Kumar OS 4."""
from kumar_os_v4_state import ensure_v4_fields,battery_level
from kumar_os_roles import resolve_os_role
def require_operational(econ,battery=0,allow_frozen=False,allow_power_save=False):
 ensure_v4_fields(econ)
 if econ.get('os_frozen') and not allow_frozen:raise PermissionError('KUMAR OS заморожена администрацией.')
 level=battery_level(econ)
 if (level<=5 or econ['os_modes'].get('power_save')) and not allow_power_save:raise PermissionError('Энергосбережение: доступны только базовые функции и зарядка.')
 if level<float(battery):raise ValueError('Недостаточно заряда батареи.')
def set_theme(econ,theme,uid=None):
 from kumar_os_modules_v4 import THEMES
 from kumar_os_plans import plan_rank
 from kumar_os_roles import is_system_owner
 meta=THEMES.get(theme)
 if not meta:raise ValueError('Неизвестная тема.')
 if theme=='aurora_ultra':
  from kumar_newyear_event import START
  import time
  if time.time()<START:raise ValueError('Тема откроется в новогодней обнове.')
 if theme=='aurora_ultra' and str(econ.get('os_plan','free')).lower()!='ultra' and not (uid is not None and is_system_owner(uid)) and resolve_os_role(uid or 0,econ) not in ('admin','owner'):raise PermissionError('Aurora доступна только ULTRA.')
 if not (uid is not None and is_system_owner(uid)) and resolve_os_role(uid or 0,econ) not in ('admin','owner') and str(econ.get('status','')).lower()!='vip' and plan_rank(econ.get('os_plan','free'))<plan_rank(meta['min_plan']):raise PermissionError('Тема недоступна на вашем тарифе.')
 econ['os_theme']=theme;return theme
