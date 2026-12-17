
import unreal

if "_PRI_TICK_HANDLE" in globals() and _PRI_TICK_HANDLE is not None:
    try:
        unreal.unregister_slate_post_tick_callback(_PRI_TICK_HANDLE)
    except Exception:
        pass
    _PRI_TICK_HANDLE = None

_worlds = unreal.EditorLevelLibrary.get_pie_worlds(False)
_was_sim = bool(_worlds)
_sx, _sy, _sz = 0.0, 0.0, 0.0
_sim_cam_loc, _sim_cam_rot = unreal.EditorLevelLibrary.get_level_viewport_camera_info()
if _was_sim:
    for _a in unreal.GameplayStatics.get_all_actors_of_class(_worlds[0], unreal.StaticMeshActor):
        if _a and _a.get_actor_label() == "Pripyat_City_S12":
            _l = _a.get_actor_location()
            _sx, _sy, _sz = _l.x, _l.y, _l.z
            break
    unreal.EditorLevelLibrary.editor_end_play()
