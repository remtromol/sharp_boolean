import bpy
from bpy.app.handlers import persistent

from . import properties, operators, ui


_MSGBUS_OWNER = object()


def _on_active_object_changed():
    ctx = bpy.context
    if ctx is None or ctx.scene is None or not hasattr(ctx.scene, "sharp_boolean"):
        return
    settings = ctx.scene.sharp_boolean
    obj = getattr(ctx, "active_object", None)
    if obj is None or obj.type != "MESH":
        return

    mod = operators.get_target_boolean_modifier(obj)
    if mod is not None:
        with properties.suppress_ui_sync():
            settings.active_mod_index = operators.get_modifier_index(obj, mod)
        operators.sync_panel_from_modifier(settings, mod)
    else:
        with properties.suppress_ui_sync():
            settings.active_mod_index = 0


def _subscribe_msgbus():
    bpy.msgbus.clear_by_owner(_MSGBUS_OWNER)
    bpy.msgbus.subscribe_rna(
        key=(bpy.types.LayerObjects, "active"),
        owner=_MSGBUS_OWNER,
        args=(),
        notify=_on_active_object_changed,
    )


@persistent
def _on_load_post(_dummy):
    _subscribe_msgbus()


def register():
    properties.register()
    operators.register()
    ui.register()
    _subscribe_msgbus()
    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)


def unregister():
    if _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)
    bpy.msgbus.clear_by_owner(_MSGBUS_OWNER)
    ui.unregister()
    operators.unregister()
    properties.unregister()


if __name__ == "__main__":
    register()
