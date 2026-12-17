
import unreal
if "_PRI_TICK_HANDLE" in globals() and _PRI_TICK_HANDLE is not None:
    try:
        unreal.unregister_slate_post_tick_callback(_PRI_TICK_HANDLE)
    except Exception:
        pass
    _PRI_TICK_HANDLE = None
rt = globals().get("_DEF_RT")
if rt:
    try:
        if getattr(rt, "fps_player", None):
            rt.fps_player.cleanup()
    except Exception:
        pass
    for sn in ("cmd_sock", "hud_send_sock", "coproc_sock"):
        sk = getattr(rt, sn, None)
        if sk:
            try:
                sk.close()
            except Exception:
                pass
    globals()["_DEF_RT"] = None
unreal.EditorLevelLibrary.editor_end_play()
print("PIE_CLEANUP_OK=1", flush=True)
