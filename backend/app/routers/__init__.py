"""业务路由汇总：跨模块聚合、库容核对一致性、通用资源路由按顺序注册。

``reconcile`` 必须先于 ``resource`` 注册：通用路由含 ``/api/{module}/{entry_id}``，
会把 ``/api/reconcile/...`` 当作模块与记录 id 匹配。
"""
from app.routers import cross_module, reconcile, resource

ROUTERS = [cross_module, reconcile, resource]
