
import unreal
if '_DEF_RT' in globals() and _DEF_RT:
    try:
        if getattr(_DEF_RT, 'fps_player', None): _DEF_RT.fps_player.cleanup()
        _DEF_RT.cmd_sock.close()
        _DEF_RT.hud_send_sock.close()
        if getattr(_DEF_RT, 'coproc_sock', None): _DEF_RT.coproc_sock.close()
    except Exception:
        pass
    _DEF_RT = None
_we = unreal.EditorLevelLibrary.get_editor_world()
unreal.EditorLevelLibrary.editor_end_play()
