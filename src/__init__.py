import bpy
from bpy.app.handlers import persistent

from . import properties, operators, ui


_MSGBUS_OWNER = object()


def _on_active_object_changed():
    ctx = bpy.context
    if ctx is None:
        return
    operators.sync_selection_state(ctx, force=True)


def _subscribe_msgbus():
    bpy.msgbus.clear_by_owner(_MSGBUS_OWNER)
    bpy.msgbus.subscribe_rna(
        key=(bpy.types.LayerObjects, "active"),
        owner=_MSGBUS_OWNER,
        args=(),
        notify=_on_active_object_changed,
    )


@persistent
def _on_depsgraph_update(_scene, _depsgraph=None):
    ctx = bpy.context
    if ctx is None:
        return
    operators.sync_selection_state(ctx, force=False)


@persistent
def _on_load_post(_dummy):
    operators.reset_selection_tracking()
    _subscribe_msgbus()


def register():
    properties.register()
    operators.register()
    ui.register()
    operators.reset_selection_tracking()
    _subscribe_msgbus()
    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)
    if _on_depsgraph_update not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph_update)


def unregister():
    if _on_depsgraph_update in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph_update)
    if _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)
    bpy.msgbus.clear_by_owner(_MSGBUS_OWNER)
    ui.unregister()
    operators.unregister()
    properties.unregister()


if __name__ == "__main__":
    register()
