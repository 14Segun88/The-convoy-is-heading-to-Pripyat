
rt = globals().get("_DEF_RT")
print(f"STEADY_GTX1650_FPS={rt.live_fps:.2f} frame_ms={rt.live_frame_ms:.2f}", flush=True)
assert float(rt.live_fps) >= 50.0, f"Steady-state FPS below 50: {rt.live_fps}"
