"""Admin-only OS actions, guarded by the existing role/permission model."""
from kumar_os_roles import has_permission,is_system_owner
def authorize(app,uid,econ,permission):
 if not(is_system_owner(uid) or has_permission(uid,econ,permission,app)):raise PermissionError('Недостаточно административных прав.')
def freeze(app,actor_id,target_econ,enabled=True):
 actor=app.get_user_economy(actor_id);authorize(app,actor_id,actor,'system_manage');target_econ['os_frozen']=bool(enabled);return target_econ['os_frozen']
def clear_viruses(app,actor_id,target_econ):
 actor=app.get_user_economy(actor_id);authorize(app,actor_id,actor,'system_manage');n=len(target_econ.get('os_viruses',[]));target_econ['os_viruses']=[];return n
def grant_plan(app,actor_id,target_econ,plan):
 actor=app.get_user_economy(actor_id);authorize(app,actor_id,actor,'plans_manage')
 from kumar_os_core import set_plan
 set_plan(target_econ,plan,by_admin=True,admin_id=actor_id);return target_econ['os_plan']
