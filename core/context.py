def global_context(request):
    ctx = {"INSTITUTE": "المعهد العالي للعلوم والتقنية – غريان",
           "SYSTEM_NAME": "منظومة مكتب شؤون أعضاء هيئة التدريس"}
    if getattr(request, "user", None) is not None and request.user.is_authenticated:
        from . import models as m
        from .sync import is_admin_pc, load_config
        cfg = load_config()
        ctx["IS_ADMIN_PC"] = is_admin_pc(cfg)
        ctx["ADMIN_PC_NAME"] = cfg.get("admin_pc_name", "")
        ctx["PENDING_REQUESTS"] = m.ChangeRequest.objects.filter(status="pending").count()
    return ctx
