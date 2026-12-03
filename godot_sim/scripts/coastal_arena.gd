extends Node3D

## Coastal Arena MVP: Sea + Shore + Buildings with real open windows + Boats + Soldiers
## Hosts DroneKamikaze (6-DOF Acro FPV), DronePrincess (Thermal FLIR Recon), HUD, and SimBridge TCP.

const FIXED_DT: float = 1.0 / 60.0

var kamikaze: DroneKamikaze = null
var princess: DronePrincess = null
var overview_cam: Camera3D = null
var bridge: SimBridge = null

var targets: Array[TargetUnit] = []
var _building_poses: Array[Dictionary] = []
var _targets_root: Node3D = null
var _world_root: Node3D = null
var _pripyat_root: Node3D = null
var _pripyat_meta: Dictionary = {}
var _world_env: WorldEnvironment = null
var _sun_light: DirectionalLight3D = null
var _explosion_mesh: MeshInstance3D = null
var _explosion_timer: float = 0.0

var current_scenario: String = "single_boat"
var sim_time: float = 0.0
var step_count: int = 0
var max_episode_s: float = 28.0
var episode_done: bool = false
var episode_hit: bool = false
var episode_fail_reason: String = ""
var hit_target_id: String = ""
var min_dist_to_target_m: float = 9999.0
var total_hits: int = 0
var total_episodes: int = 0

var step_mode: bool = false
var active_cam_mode: String = "kamikaze"  # "kamikaze", "princess", "overview"
var _rng := RandomNumberGenerator.new()

# HUD nodes
var _hud_layer: CanvasLayer = null
var _hud_label: Label = null
var _hud_result_label: Label = null
var _crosshair_h: ColorRect = null
var _crosshair_v: ColorRect = null
var _thermal_overlay: ColorRect = null
var _pip_rect: TextureRect = null
var _pip_label: Label = null
var _manual_control_active: bool = true


func _ready() -> void:
	_rng.randomize()
	_build_environment()
	_build_world_static()
	_build_drones()
	_build_explosion_fx()
	_build_hud()
	_start_bridge()
	reset_scenario(_parse_initial_scenario(), 0)
	_set_camera_mode("kamikaze")


func _parse_initial_scenario() -> String:
	var all_args := PackedStringArray()
	all_args.append_array(OS.get_cmdline_args())
	all_args.append_array(OS.get_cmdline_user_args())
	for arg in all_args:
		if arg.begins_with("--scenario="):
			var s := arg.substr("--scenario=".length()).strip_edges()
			if not s.is_empty():
				return s
	return "pripyat_city"


func _parse_bridge_port() -> int:
	var all_args := PackedStringArray()
	all_args.append_array(OS.get_cmdline_args())
	all_args.append_array(OS.get_cmdline_user_args())
	for arg in all_args:
		if arg.begins_with("--bridge-port="):
			var v := int(arg.substr("--bridge-port=".length()))
			if v > 1024 and v < 65535:
				return v
	return 19850


func _start_bridge() -> void:
	bridge = SimBridge.new()
	bridge.name = "SimBridge"
	add_child(bridge)
	bridge.start_bridge(_parse_bridge_port(), Callable(self, "_handle_bridge_msg"))


func _build_environment() -> void:
	var env := Environment.new()
	var sky := Sky.new()
	var sky_mat := ProceduralSkyMaterial.new()
	sky_mat.sky_top_color = Color(0.28, 0.52, 0.82)
	sky_mat.sky_horizon_color = Color(0.68, 0.80, 0.90)
	sky_mat.ground_bottom_color = Color(0.08, 0.18, 0.28)
	sky_mat.ground_horizon_color = Color(0.45, 0.58, 0.68)
	sky.sky_material = sky_mat
	env.background_mode = Environment.BG_SKY
	env.sky = sky
	env.ambient_light_source = Environment.AMBIENT_SOURCE_SKY
	env.ambient_light_energy = 0.65
	env.fog_enabled = true
	env.fog_light_color = Color(0.68, 0.78, 0.86)
	env.fog_density = 0.0012

	var we := WorldEnvironment.new()
	we.environment = env
	add_child(we)
	_world_env = we

	var sun := DirectionalLight3D.new()
	sun.rotation_degrees = Vector3(-48.0, 32.0, 0.0)
	sun.light_energy = 1.25
	sun.shadow_enabled = true
	sun.light_cull_mask = 1
	add_child(sun)
	_sun_light = sun


func _apply_atmosphere(is_pripyat: bool) -> void:
	if _world_env == null or _world_env.environment == null:
		return
	var env := _world_env.environment
	var sky_mat := env.sky.sky_material as ProceduralSkyMaterial if env.sky != null else null
	if is_pripyat:
		# Moody overcast S.T.A.L.K.E.R. Pripyat atmosphere with desaturated haze
		if sky_mat != null:
			sky_mat.sky_top_color = Color(0.28, 0.34, 0.37)
			sky_mat.sky_horizon_color = Color(0.55, 0.59, 0.56)
			sky_mat.ground_bottom_color = Color(0.14, 0.16, 0.14)
			sky_mat.ground_horizon_color = Color(0.42, 0.45, 0.41)
		env.ambient_light_energy = 0.72
		env.fog_light_color = Color(0.52, 0.56, 0.53)
		env.fog_density = 0.0020
		if _sun_light != null:
			_sun_light.rotation_degrees = Vector3(-28.0, 42.0, 0.0)
			_sun_light.light_energy = 0.95
			_sun_light.light_color = Color(0.96, 0.91, 0.82)
	else:
		if sky_mat != null:
			sky_mat.sky_top_color = Color(0.28, 0.52, 0.82)
			sky_mat.sky_horizon_color = Color(0.68, 0.80, 0.90)
			sky_mat.ground_bottom_color = Color(0.08, 0.18, 0.28)
			sky_mat.ground_horizon_color = Color(0.45, 0.58, 0.68)
		env.ambient_light_energy = 0.65
		env.fog_light_color = Color(0.68, 0.78, 0.86)
		env.fog_density = 0.0012
		if _sun_light != null:
			_sun_light.rotation_degrees = Vector3(-48.0, 32.0, 0.0)
			_sun_light.light_energy = 1.25
			_sun_light.light_color = Color(1.0, 1.0, 1.0)


func _ensure_pripyat_loaded() -> void:
	if _pripyat_root != null:
		return
	var built := PripyatCityBuilder.build_pripyat_root()
	_pripyat_root = built["root"] as Node3D
	_pripyat_meta = built["meta"] as Dictionary
	add_child(_pripyat_root)


func _vec3_from_arr(arr, fallback: Vector3) -> Vector3:
	if arr is Array and arr.size() >= 3:
		return Vector3(float(arr[0]), float(arr[1]), float(arr[2]))
	return fallback


func _make_dual_box(
	parent: Node3D,
	node_name: String,
	pos: Vector3,
	size: Vector3,
	rgb_color: Color,
	thermal_gray: float,
	roughness: float = 0.75
) -> void:
	var bm := BoxMesh.new()
	bm.size = size

	var mi_rgb := MeshInstance3D.new()
	mi_rgb.name = node_name
	mi_rgb.mesh = bm
	mi_rgb.position = pos
	mi_rgb.layers = 1
	var mat := StandardMaterial3D.new()
	mat.albedo_color = rgb_color
	mat.roughness = roughness
	mi_rgb.material_override = mat
	parent.add_child(mi_rgb)

	var mi_th := MeshInstance3D.new()
	mi_th.name = node_name + "_Thermal"
	mi_th.mesh = bm
	mi_th.position = pos
	mi_th.layers = 2
	mi_th.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	var tmat := StandardMaterial3D.new()
	tmat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	tmat.albedo_color = Color(thermal_gray, thermal_gray, thermal_gray, 1.0)
	mi_th.material_override = tmat
	parent.add_child(mi_th)


func _build_world_static() -> void:
	_world_root = Node3D.new()
	_world_root.name = "WorldStatic"
	add_child(_world_root)

	# Ocean plane at y = 0 (RGB deep coastal blue, Thermal cold dark gray 0.10)
	_make_dual_box(
		_world_root,
		"Ocean",
		Vector3(0.0, -0.5, -100.0),
		Vector3(1600.0, 1.0, 1600.0),
		Color(0.08, 0.24, 0.38),
		0.10,
		0.22
	)

	# Coastal shoreline & concrete quay starting at z = -125 northward
	_make_dual_box(
		_world_root,
		"CoastSand",
		Vector3(0.0, 0.25, -240.0),
		Vector3(600.0, 0.9, 230.0),
		Color(0.56, 0.52, 0.42),
		0.17,
		0.92
	)
	_make_dual_box(
		_world_root,
		"CoastalPier",
		Vector3(0.0, 0.65, -126.0),
		Vector3(110.0, 1.4, 10.0),
		Color(0.45, 0.45, 0.44),
		0.20,
		0.85
	)
	# Distant coastal hills for visual horizon reference
	_make_dual_box(
		_world_root,
		"DistantHillL",
		Vector3(-120.0, 14.0, -290.0),
		Vector3(190.0, 28.0, 80.0),
		Color(0.28, 0.36, 0.24),
		0.15,
		0.95
	)
	_make_dual_box(
		_world_root,
		"DistantHillR",
		Vector3(135.0, 18.0, -310.0),
		Vector3(210.0, 36.0, 90.0),
		Color(0.25, 0.33, 0.22),
		0.15,
		0.95
	)

	_targets_root = Node3D.new()
	_targets_root.name = "DynamicTargets"
	add_child(_targets_root)


func _build_drones() -> void:
	kamikaze = DroneKamikaze.new()
	kamikaze.name = "Kamikaze_1"
	add_child(kamikaze)

	princess = DronePrincess.new()
	princess.name = "Princess_1"
	add_child(princess)

	overview_cam = Camera3D.new()
	overview_cam.name = "OverviewCam"
	overview_cam.fov = 62.0
	overview_cam.near = 0.5
	overview_cam.far = 1400.0
	overview_cam.cull_mask = 1
	overview_cam.position = Vector3(-48.0, 52.0, 26.0)
	add_child(overview_cam)
	overview_cam.look_at(Vector3(0.0, 4.0, -95.0), Vector3.UP)


func _build_explosion_fx() -> void:
	_explosion_mesh = MeshInstance3D.new()
	var sm := SphereMesh.new()
	sm.radius = 1.0
	sm.height = 2.0
	_explosion_mesh.mesh = sm
	var mat := StandardMaterial3D.new()
	mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	mat.albedo_color = Color(1.0, 0.58, 0.12, 0.92)
	mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	_explosion_mesh.material_override = mat
	_explosion_mesh.layers = 3
	_explosion_mesh.visible = false
	add_child(_explosion_mesh)


func _build_hud() -> void:
	_hud_layer = CanvasLayer.new()
	add_child(_hud_layer)

	# Thermal subtle overlay (active only in Princess view)
	_thermal_overlay = ColorRect.new()
	_thermal_overlay.set_anchors_preset(Control.PRESET_FULL_RECT)
	_thermal_overlay.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_thermal_overlay.visible = false
	var sh: Resource = load("res://shaders/thermal_overlay.gdshader")
	if sh is Shader:
		var smat := ShaderMaterial.new()
		smat.shader = sh as Shader
		_thermal_overlay.material = smat
	_hud_layer.add_child(_thermal_overlay)

	# Top info panel
	var top_bg := ColorRect.new()
	top_bg.color = Color(0.03, 0.05, 0.08, 0.68)
	top_bg.position = Vector2(10, 10)
	top_bg.size = Vector2(760, 62)
	_hud_layer.add_child(top_bg)

	_hud_label = Label.new()
	_hud_label.position = Vector2(20, 14)
	_hud_label.size = Vector2(745, 56)
	_hud_label.add_theme_font_size_override("font_size", 15)
	_hud_label.add_theme_color_override("font_color", Color(0.92, 0.98, 0.94))
	_hud_layer.add_child(_hud_label)

	# Center impact / status banner
	_hud_result_label = Label.new()
	_hud_result_label.position = Vector2(390, 92)
	_hud_result_label.size = Vector2(500, 44)
	_hud_result_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	_hud_result_label.add_theme_font_size_override("font_size", 28)
	_hud_result_label.add_theme_color_override("font_color", Color(1.0, 0.9, 0.25))
	_hud_layer.add_child(_hud_result_label)

	# Center FPV crosshair
	_crosshair_h = ColorRect.new()
	_crosshair_h.color = Color(0.2, 1.0, 0.4, 0.85)
	_crosshair_h.size = Vector2(26, 2)
	_hud_layer.add_child(_crosshair_h)

	_crosshair_v = ColorRect.new()
	_crosshair_v.color = Color(0.2, 1.0, 0.4, 0.85)
	_crosshair_v.size = Vector2(2, 26)
	_hud_layer.add_child(_crosshair_v)

	# Top-right PiP Thermal preview from Princess!
	var pip_frame := ColorRect.new()
	pip_frame.color = Color(0.08, 0.14, 0.18, 0.85)
	pip_frame.position = Vector2(936, 10)
	pip_frame.size = Vector2(334, 212)
	_hud_layer.add_child(pip_frame)

	_pip_rect = TextureRect.new()
	_pip_rect.position = Vector2(941, 32)
	_pip_rect.size = Vector2(324, 184)
	_pip_rect.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
	_pip_rect.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
	if princess != null and princess.thermal_viewport != null:
		_pip_rect.texture = princess.thermal_viewport.get_texture()
	_hud_layer.add_child(_pip_rect)

	_pip_label = Label.new()
	_pip_label.position = Vector2(944, 12)
	_pip_label.text = "PRINCESS FLIR THERMAL [2]"
	_pip_label.add_theme_font_size_override("font_size", 13)
	_pip_label.add_theme_color_override("font_color", Color(0.70, 0.96, 1.0))
	_hud_layer.add_child(_pip_label)


func _set_camera_mode(mode: String) -> void:
	active_cam_mode = mode
	if kamikaze != null and kamikaze.display_camera != null:
		kamikaze.display_camera.current = (mode == "kamikaze")
	if princess != null and princess.display_camera != null:
		princess.display_camera.current = (mode == "princess")
	if overview_cam != null:
		overview_cam.current = (mode == "overview")

	var show_cross := (mode == "kamikaze" or mode == "princess")
	if _crosshair_h != null:
		_crosshair_h.visible = show_cross
	if _crosshair_v != null:
		_crosshair_v.visible = show_cross
	if _thermal_overlay != null:
		_thermal_overlay.visible = (mode == "princess")
	if _pip_rect != null and kamikaze != null and princess != null:
		if mode == "princess":
			_pip_rect.texture = kamikaze.fpv_viewport.get_texture()
			_pip_label.text = "KAMIKAZE FPV 4:3 [1]"
		else:
			_pip_rect.texture = princess.thermal_viewport.get_texture()
			_pip_label.text = "PRINCESS FLIR THERMAL [2]"


func _clear_targets() -> void:
	targets.clear()
	_building_poses.clear()
	if _targets_root != null:
		for child in _targets_root.get_children():
			child.queue_free()


func _spawn_boat(tid: String, pos: Vector3, heading_deg: float, speed_mps: float) -> TargetUnit:
	var u := TargetUnit.new()
	u.target_id = tid
	u.class_name_str = "boat"
	u.zone = "outdoor"
	u.position = pos
	u.rotation_degrees = Vector3(0.0, -heading_deg, 0.0)
	u.bounds_center_offset = Vector3(0.0, 2.0, 0.0)
	u.bounds_half_extents = Vector3(2.15, 2.15, 6.8)
	u.hit_margin_m = 1.05
	u.patrol_speed_mps = speed_mps
	u.patrol_heading_deg = heading_deg
	u.patrol_origin = pos
	u.thermal_temp = 0.96
	u.bob_phase = _rng.randf_range(0.0, TAU)
	_targets_root.add_child(u)
	u.setup_visual("res://assets/models/patrol_boat.glb", Vector3(4.0, 4.0, 13.5), Color(0.28, 0.34, 0.40))
	targets.append(u)
	return u


func _spawn_soldier(tid: String, pos: Vector3, zone_name: String, yaw_deg: float = 180.0) -> TargetUnit:
	var u := TargetUnit.new()
	u.target_id = tid
	u.class_name_str = "soldier"
	u.zone = zone_name
	u.position = pos
	u.rotation_degrees = Vector3(0.0, -yaw_deg, 0.0)
	u.bounds_center_offset = Vector3(0.0, 0.95, 0.0)
	u.bounds_half_extents = Vector3(0.42, 0.92, 0.42)
	u.hit_margin_m = 1.15
	u.thermal_temp = 1.0
	_targets_root.add_child(u)
	u.setup_visual("res://assets/models/soldier.glb", Vector3(0.6, 1.8, 0.5), Color(0.26, 0.32, 0.20))
	targets.append(u)
	return u


func _spawn_building_with_windows(bid: String, pos: Vector3, add_window_targets: bool, add_indoor_soldiers: bool) -> void:
	# Rotate Y=180 deg so Blender +Y front facade (Godot -Z) faces +Z toward approaching bay drones!
	var bnode := Node3D.new()
	bnode.name = bid
	bnode.position = pos
	bnode.rotation_degrees = Vector3(0.0, 180.0, 0.0)
	_targets_root.add_child(bnode)

	var loaded := MeshLoader.load_glb_scene("res://assets/models/coastal_building.glb")
	if loaded == null:
		loaded = Node3D.new()
		var mi := MeshInstance3D.new()
		var bm := BoxMesh.new()
		bm.size = Vector3(14.0, 8.2, 10.0)
		mi.mesh = bm
		mi.position = Vector3(0.0, 4.1, 0.0)
		loaded.add_child(mi)
	MeshLoader.set_layers_recursive(loaded, 1)
	bnode.add_child(loaded)
	var th := MeshLoader.build_thermal_proxy(loaded, 0.23)
	bnode.add_child(th)

	_building_poses.append({"id": bid, "pos": pos})

	# Window openings on front (+Z) wall at local x = -3.4 and +3.4, floors y = 2.1 and 6.1
	var win_specs := [
		{"tag": "f2_r", "dx": 3.4, "y": 6.1, "floor_y": 4.16},
		{"tag": "f2_l", "dx": -3.4, "y": 6.1, "floor_y": 4.16},
		{"tag": "f1_r", "dx": 3.4, "y": 2.1, "floor_y": 0.30},
	]
	if add_window_targets:
		var ws: Dictionary = win_specs[0]
		var wt := TargetUnit.new()
		wt.target_id = "%s_win_%s" % [bid, ws["tag"]]
		wt.class_name_str = "window_opening"
		wt.zone = "indoor"
		wt.position = pos + Vector3(float(ws["dx"]), float(ws["y"]), 4.75)
		wt.bounds_center_offset = Vector3.ZERO
		wt.bounds_half_extents = Vector3(1.25, 0.95, 0.45)
		wt.hit_margin_m = 0.55
		wt.thermal_temp = 0.14
		_targets_root.add_child(wt)
		wt.setup_visual("", Vector3.ONE, Color.BLACK, false)
		targets.append(wt)

	if add_indoor_soldiers:
		var ws0: Dictionary = win_specs[0]
		_spawn_soldier(
			"%s_indoor_f2" % bid,
			pos + Vector3(float(ws0["dx"]), float(ws0["floor_y"]), 2.65),
			"indoor",
			180.0
		)


func reset_scenario(scenario_name: String = "single_boat", seed_val: int = 0) -> void:
	current_scenario = scenario_name
	if seed_val != 0:
		_rng.seed = seed_val
	else:
		_rng.randomize()

	_clear_targets()
	sim_time = 0.0
	step_count = 0
	episode_done = false
	episode_hit = false
	episode_fail_reason = ""
	hit_target_id = ""
	min_dist_to_target_m = 9999.0
	_explosion_timer = 0.0
	if _explosion_mesh != null:
		_explosion_mesh.visible = false

	var is_pripyat := (scenario_name == "pripyat_city" or scenario_name == "pripyat_port")
	if is_pripyat:
		_ensure_pripyat_loaded()
	if _world_root != null:
		_world_root.visible = not is_pripyat
	if _pripyat_root != null:
		_pripyat_root.visible = is_pripyat
	_apply_atmosphere(is_pripyat)

	if scenario_name == "pripyat_city":
		var cs := _vec3_from_arr(_pripyat_meta.get("central_square"), Vector3(-257.0, 0.0, -33.0))
		var rp := _vec3_from_arr(_pripyat_meta.get("river_port"), Vector3(800.0, 0.0, 33.0))
		# Enemy squad deployed on ruined Pripyat Central Square (Energetik plaza)
		_spawn_soldier("pripyat_sq_1", cs + Vector3(_rng.randf_range(-6.0, 6.0), 0.1, _rng.randf_range(-6.0, 6.0)), "outdoor", 180.0)
		_spawn_soldier("pripyat_sq_2", cs + Vector3(11.0, 0.1, -9.0), "outdoor", 200.0)
		_spawn_soldier("pripyat_sq_3", cs + Vector3(-12.0, 0.1, 8.0), "outdoor", 160.0)
		# Patrol boat cruising Pripyat River bay in the east
		_spawn_boat("pripyat_boat_1", rp + Vector3(135.0, -0.15, -20.0), 15.0, 2.2)
		var kx := cs.x + _rng.randf_range(-18.0, 18.0)
		var ky := _rng.randf_range(44.0, 54.0)
		var kz := cs.z + 118.0
		kamikaze.reset_state(Vector3(kx, ky, kz), _rng.randf_range(-6.0, 6.0), -18.0, 16.0)
		princess.reset_state(cs + Vector3(-52.0, 86.0, 52.0), 42.0, -48.0)
	elif scenario_name == "pripyat_port":
		var rp := _vec3_from_arr(_pripyat_meta.get("river_port"), Vector3(800.0, 0.0, 33.0))
		var b1_pos := rp + Vector3(_rng.randf_range(105.0, 130.0), -0.15, _rng.randf_range(-28.0, 22.0))
		var b2_pos := rp + Vector3(_rng.randf_range(155.0, 185.0), -0.15, _rng.randf_range(25.0, 65.0))
		_spawn_boat("pripyat_boat_1", b1_pos, 18.0 if _rng.randf() > 0.5 else 198.0, _rng.randf_range(1.2, 3.0))
		_spawn_boat("pripyat_boat_2", b2_pos, 190.0, 1.8)
		_spawn_soldier("port_guard_1", rp + Vector3(24.0, 0.1, -34.0), "outdoor", 90.0)
		kamikaze.reset_state(rp + Vector3(-10.0, _rng.randf_range(38.0, 44.0), _rng.randf_range(-16.0, 16.0)), 90.0 + _rng.randf_range(-6.0, 6.0), -16.0, 16.0)
		princess.reset_state(rp + Vector3(15.0, 68.0, 88.0), 48.0, -34.0)
	elif scenario_name == "window_strike":
		_spawn_building_with_windows("bldg_1", Vector3(0.0, 0.0, -108.0), true, true)
		var kx := _rng.randf_range(-10.0, 10.0)
		var ky := _rng.randf_range(14.0, 22.0)
		kamikaze.reset_state(Vector3(kx, ky, -8.0), _rng.randf_range(-8.0, 8.0), -14.0, 14.0)
		princess.reset_state(Vector3(-24.0, 38.0, -45.0), 22.0, -28.0)
	elif scenario_name == "coastal_swarm":
		_spawn_boat("boat_1", Vector3(_rng.randf_range(-24.0, -8.0), 0.0, _rng.randf_range(-82.0, -68.0)), 65.0, 2.2)
		_spawn_boat("boat_2", Vector3(_rng.randf_range(12.0, 30.0), 0.0, _rng.randf_range(-104.0, -88.0)), -75.0, 1.8)
		_spawn_building_with_windows("bldg_west", Vector3(-22.0, 0.7, -142.0), true, true)
		_spawn_building_with_windows("bldg_east", Vector3(22.0, 0.7, -142.0), false, true)
		_spawn_soldier("soldier_pier_1", Vector3(-8.0, 1.35, -124.0), "outdoor", 180.0)
		_spawn_soldier("soldier_pier_2", Vector3(10.0, 1.35, -124.0), "outdoor", 180.0)
		kamikaze.reset_state(Vector3(_rng.randf_range(-8.0, 8.0), 28.0, 0.0), 0.0, -16.0, 15.0)
		princess.reset_state(Vector3(-34.0, 56.0, -28.0), 18.0, -32.0)
	else:
		# Default: "single_boat" — crisp open-water engagement for calibrating/testing Kamikaze strikes
		var bx := _rng.randf_range(-24.0, 24.0)
		var bz := _rng.randf_range(-115.0, -85.0)
		var b_hdg := _rng.randf_range(50.0, 130.0) * (1.0 if _rng.randf() > 0.5 else -1.0)
		var b_spd := _rng.randf_range(0.0, 3.0)
		_spawn_boat("boat_1", Vector3(bx, 0.0, bz), b_hdg, b_spd)
		# Background shore buildings for realistic coastal horizon cues
		_spawn_building_with_windows("bldg_bg", Vector3(0.0, 0.7, -155.0), false, false)
		var ky := _rng.randf_range(22.0, 30.0)
		kamikaze.reset_state(Vector3(0.0, ky, 0.0), _rng.randf_range(-6.0, 6.0), -16.0, 15.0)
		princess.reset_state(Vector3(-32.0, 52.0, -22.0), 22.0, -32.0)


func _is_pripyat_active() -> bool:
	return _pripyat_root != null and _pripyat_root.visible


func _check_pripyat_physics_crash() -> bool:
	if not _is_pripyat_active():
		return false
	var space := get_world_3d().direct_space_state
	if space == null:
		return false
	if kamikaze.prev_position.distance_squared_to(kamikaze.position) < 1e-6:
		return false
	var query := PhysicsRayQueryParameters3D.create(kamikaze.prev_position, kamikaze.position, 1)
	var hit_res := space.intersect_ray(query)
	if not hit_res.is_empty():
		var hpos: Vector3 = hit_res.get("position", kamikaze.position)
		_trigger_explosion(hpos, false, "", "pripyat_collision")
		return true
	return false


func _check_building_wall_crash(pt: Vector3) -> bool:
	# Analytical solid-wall check that leaves the 4 front (+Z) windows OPEN for fly-through!
	for bp in _building_poses:
		var origin: Vector3 = bp["pos"]
		var rel := pt - origin
		if absf(rel.x) > 7.35 or rel.y < 0.0 or rel.y > 8.65 or absf(rel.z) > 5.35:
			continue
		# Check if passing cleanly through one of the 4 open front windows (z in [+4.2 .. +5.4])
		var in_win_x := (absf(rel.x - 3.4) < 1.20) or (absf(rel.x + 3.4) < 1.20)
		var in_win_y := (rel.y > 1.15 and rel.y < 3.05) or (rel.y > 5.15 and rel.y < 7.05)
		if rel.z > 4.0 and in_win_x and in_win_y:
			return false
		# Inside open interior rooms (behind front wall, between floor slabs)
		var in_room_f1 := (rel.y > 0.45 and rel.y < 3.75)
		var in_room_f2 := (rel.y > 4.30 and rel.y < 7.80)
		if absf(rel.x) < 6.45 and absf(rel.z) < 4.45 and (in_room_f1 or in_room_f2):
			return false
		# Otherwise collided with concrete wall, roof, or floor slab
		return true
	return false


func _trigger_explosion(world_pos: Vector3, is_hit: bool, tid: String, reason: String) -> void:
	kamikaze.mark_detonated()
	episode_done = true
	episode_hit = is_hit
	hit_target_id = tid
	episode_fail_reason = reason
	total_episodes += 1
	if is_hit:
		total_hits += 1
	if _explosion_mesh != null:
		_explosion_mesh.position = world_pos
		_explosion_mesh.scale = Vector3.ONE * 0.6
		_explosion_mesh.visible = true
		_explosion_timer = 0.75


func _step_simulation(dt: float) -> void:
	sim_time += dt
	step_count += 1

	for t in targets:
		t.step_motion(dt, sim_time)
	princess.step_physics(dt)

	if not episode_done and kamikaze.alive:
		kamikaze.step_physics(dt)

		# Track minimum distance to closest alive physical target
		var hit_found: TargetUnit = null
		for t in targets:
			if not t.alive:
				continue
			if t.class_name_str == "window_opening":
				continue
			var d := t.distance_to_point(kamikaze.position)
			if d < min_dist_to_target_m:
				min_dist_to_target_m = d
			if t.check_segment_hit(kamikaze.prev_position, kamikaze.position):
				hit_found = t
				break

		if hit_found != null:
			min_dist_to_target_m = 0.0
			hit_found.mark_destroyed()
			_trigger_explosion(kamikaze.position, true, hit_found.target_id, "hit")
		elif kamikaze.position.y <= 0.25:
			_trigger_explosion(kamikaze.position, false, "", "water_crash")
		elif _check_pripyat_physics_crash():
			pass
		elif _check_building_wall_crash(kamikaze.position):
			_trigger_explosion(kamikaze.position, false, "", "wall_crash")
		elif sim_time >= max_episode_s:
			episode_done = true
			episode_hit = false
			episode_fail_reason = "timeout"
			total_episodes += 1
		elif kamikaze.position.length() > (1500.0 if _is_pripyat_active() else 450.0) or kamikaze.position.y > 260.0:
			episode_done = true
			episode_hit = false
			episode_fail_reason = "out_of_bounds"
			total_episodes += 1

	if _explosion_timer > 0.0 and _explosion_mesh != null:
		_explosion_timer = maxf(0.0, _explosion_timer - dt)
		var prog := 1.0 - (_explosion_timer / 0.75)
		var rad := lerpf(0.8, 7.5 if episode_hit else 3.8, prog)
		_explosion_mesh.scale = Vector3.ONE * rad
		var mat := _explosion_mesh.material_override as StandardMaterial3D
		if mat != null:
			mat.albedo_color = Color(1.0, lerpf(0.75, 0.20, prog), 0.08, maxf(0.0, 1.0 - prog))
		if _explosion_timer <= 0.0:
			_explosion_mesh.visible = false


func _project_target_in_camera(t: TargetUnit, cam: Camera3D, vp_size: Vector2i) -> Dictionary:
	if cam == null or not t.alive:
		return {"visible": false}
	var center_w := t.get_world_center()
	if cam.is_position_behind(center_w):
		return {"visible": false}

	var corners := t.get_world_corners()
	var min_x := 1e9
	var min_y := 1e9
	var max_x := -1e9
	var max_y := -1e9
	var any_in_front := false
	for c in corners:
		if cam.is_position_behind(c):
			continue
		any_in_front = true
		var p := cam.unproject_position(c)
		min_x = minf(min_x, p.x)
		min_y = minf(min_y, p.y)
		max_x = maxf(max_x, p.x)
		max_y = maxf(max_y, p.y)

	if not any_in_front:
		return {"visible": false}

	var w := float(vp_size.x)
	var h := float(vp_size.y)
	min_x = clampf(min_x, 0.0, w)
	min_y = clampf(min_y, 0.0, h)
	max_x = clampf(max_x, 0.0, w)
	max_y = clampf(max_y, 0.0, h)
	if (max_x - min_x) < 2.0 or (max_y - min_y) < 2.0:
		return {"visible": false}

	var cx := 0.5 * (min_x + max_x)
	var cy := 0.5 * (min_y + max_y)
	return {
		"visible": true,
		"bbox": [snappedf(min_x, 0.1), snappedf(min_y, 0.1), snappedf(max_x, 0.1), snappedf(max_y, 0.1)],
		"center": [snappedf(cx, 0.1), snappedf(cy, 0.1)],
		"err_xy": [
			snappedf((cx - 0.5 * w) / maxf(1.0, 0.5 * w), 0.0001),
			snappedf((cy - 0.5 * h) / maxf(1.0, 0.5 * h), 0.0001),
		],
		"frame_size": [vp_size.x, vp_size.y],
	}


func _build_state_payload(want_frames: Array = []) -> Dictionary:
	var target_list: Array = []
	for t in targets:
		var cw := t.get_world_center()
		var dist_k := kamikaze.position.distance_to(cw)
		var dist_p := princess.position.distance_to(cw)
		var t_vel := Vector3.ZERO
		if t.alive and t.class_name_str == "boat" and absf(t.patrol_speed_mps) > 0.01:
			var yr := deg_to_rad(t.patrol_heading_deg)
			t_vel = Vector3(sin(yr), 0.0, -cos(yr)) * t.patrol_speed_mps
		target_list.append({
			"id": t.target_id,
			"class_name": t.class_name_str,
			"zone": t.zone,
			"alive": t.alive,
			"pos": [snappedf(cw.x, 0.01), snappedf(cw.y, 0.01), snappedf(cw.z, 0.01)],
			"vel": [snappedf(t_vel.x, 0.01), snappedf(t_vel.y, 0.01), snappedf(t_vel.z, 0.01)],
			"dist_from_kamikaze_m": snappedf(dist_k, 0.02),
			"dist_from_princess_m": snappedf(dist_p, 0.02),
			"in_cam_kamikaze": _project_target_in_camera(t, kamikaze.fpv_camera, kamikaze.fpv_viewport.size),
			"in_cam_princess": _project_target_in_camera(t, princess.thermal_camera, princess.thermal_viewport.size),
		})

	var frames_dict: Dictionary = {}
	for unit_name in want_frames:
		var uname := str(unit_name)
		if uname == "kamikaze_1":
			frames_dict[uname] = kamikaze.capture_jpeg_b64(0.78)
		elif uname == "princess_1":
			frames_dict[uname] = princess.capture_jpeg_b64(0.80)

	return {
		"ok": true,
		"scenario": current_scenario,
		"t": snappedf(sim_time, 0.001),
		"step": step_count,
		"done": episode_done,
		"hit": episode_hit,
		"hit_target_id": hit_target_id,
		"fail_reason": episode_fail_reason,
		"min_dist_m": snappedf(min_dist_to_target_m, 0.02),
		"total_hits": total_hits,
		"total_episodes": total_episodes,
		"units": {
			"kamikaze_1": kamikaze.get_telemetry_dict(),
			"princess_1": princess.get_telemetry_dict(),
		},
		"targets": target_list,
		"frames_b64": frames_dict,
	}


func _apply_units_control(units_dict: Dictionary) -> void:
	if units_dict.has("kamikaze_1") and units_dict["kamikaze_1"] is Dictionary:
		var k: Dictionary = units_dict["kamikaze_1"]
		kamikaze.set_control(
			float(k.get("throttle", kamikaze.cmd_throttle)),
			float(k.get("pitch_rate", 0.0)),
			float(k.get("roll_rate", 0.0)),
			float(k.get("yaw_rate", 0.0))
		)
	if units_dict.has("princess_1") and units_dict["princess_1"] is Dictionary:
		var p: Dictionary = units_dict["princess_1"]
		princess.set_control(
			float(p.get("vx", 0.0)),
			float(p.get("vy", 0.0)),
			float(p.get("vz", 0.0)),
			float(p.get("yaw_rate", 0.0)),
			float(p.get("gimbal_rate", 0.0))
		)


func _handle_bridge_msg(msg: Dictionary) -> Dictionary:
	var cmd := str(msg.get("cmd", "state"))
	var want_frames: Array = msg.get("want_frames", []) if msg.get("want_frames") is Array else []

	if cmd == "ping":
		return {"ok": true, "pong": true, "scenario": current_scenario, "t": snappedf(sim_time, 0.001)}

	if cmd == "reset":
		var scen := str(msg.get("scenario", current_scenario))
		var seed_v := int(msg.get("seed", 0))
		if msg.has("step_mode"):
			step_mode = bool(msg.get("step_mode"))
		reset_scenario(scen, seed_v)
		return _build_state_payload(want_frames)

	if cmd == "set_config":
		if msg.has("time_scale"):
			Engine.time_scale = clampf(float(msg["time_scale"]), 0.25, 8.0)
		if msg.has("step_mode"):
			step_mode = bool(msg["step_mode"])
		if msg.has("camera_mode"):
			_set_camera_mode(str(msg["camera_mode"]))
		return {"ok": true, "time_scale": Engine.time_scale, "step_mode": step_mode, "camera_mode": active_cam_mode}

	if cmd == "step":
		step_mode = true
		_manual_control_active = false
		if msg.has("units") and msg["units"] is Dictionary:
			_apply_units_control(msg["units"])
		var n_ticks := clampi(int(msg.get("n_ticks", 1)), 1, 20)
		for _i in range(n_ticks):
			_step_simulation(FIXED_DT)
			if episode_done:
				break
		return _build_state_payload(want_frames)

	if cmd == "control":
		step_mode = false
		_manual_control_active = false
		if msg.has("units") and msg["units"] is Dictionary:
			_apply_units_control(msg["units"])
		return _build_state_payload(want_frames)

	return _build_state_payload(want_frames)


func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventKey and event.pressed and not event.echo:
		var kc := (event as InputEventKey).keycode
		if kc == KEY_1:
			_set_camera_mode("kamikaze")
		elif kc == KEY_2:
			_set_camera_mode("princess")
		elif kc == KEY_3:
			_set_camera_mode("overview")
		elif kc == KEY_R:
			reset_scenario(current_scenario, 0)
		elif kc == KEY_F1:
			reset_scenario("single_boat", 0)
		elif kc == KEY_F2:
			reset_scenario("coastal_swarm", 0)
		elif kc == KEY_F3:
			reset_scenario("window_strike", 0)
		elif kc == KEY_F4:
			reset_scenario("pripyat_city", 0)
		elif kc == KEY_F5:
			reset_scenario("pripyat_port", 0)


func _read_manual_keyboard() -> void:
	if bridge != null and bridge.is_client_connected() and not _manual_control_active:
		return
	var thr := 0.48
	if Input.is_key_pressed(KEY_W):
		thr = 0.78
	elif Input.is_key_pressed(KEY_S):
		thr = 0.22
	var pitch := 0.0
	if Input.is_key_pressed(KEY_UP) or Input.is_key_pressed(KEY_I):
		pitch = -0.55
	elif Input.is_key_pressed(KEY_DOWN) or Input.is_key_pressed(KEY_K):
		pitch = 0.55
	var roll := 0.0
	if Input.is_key_pressed(KEY_RIGHT) or Input.is_key_pressed(KEY_L):
		roll = 0.55
	elif Input.is_key_pressed(KEY_LEFT) or Input.is_key_pressed(KEY_J):
		roll = -0.55
	var yaw := 0.0
	if Input.is_key_pressed(KEY_D):
		yaw = 0.55
	elif Input.is_key_pressed(KEY_A):
		yaw = -0.55
	kamikaze.set_control(thr, pitch, roll, yaw)


func _physics_process(delta: float) -> void:
	if bridge != null:
		bridge.poll_bridge()
		if not bridge.is_client_connected():
			_manual_control_active = true
			step_mode = false

	if not step_mode:
		_read_manual_keyboard()
		_step_simulation(delta)


func _process(_delta: float) -> void:
	# Keep crosshair centered on viewport resize
	var vp := get_viewport().get_visible_rect().size
	if _crosshair_h != null:
		_crosshair_h.position = Vector2(vp.x * 0.5 - 13.0, vp.y * 0.5 - 1.0)
	if _crosshair_v != null:
		_crosshair_v.position = Vector2(vp.x * 0.5 - 1.0, vp.y * 0.5 - 13.0)
	if _thermal_overlay != null and _thermal_overlay.visible and _thermal_overlay.material is ShaderMaterial:
		(_thermal_overlay.material as ShaderMaterial).set_shader_parameter("time_sec", sim_time)

	# Smoothly track Kamikaze in overview camera
	if overview_cam != null and active_cam_mode == "overview" and kamikaze != null:
		if _is_pripyat_active():
			var off := Vector3(-32.0, 26.0, 38.0) if current_scenario == "pripyat_city" else Vector3(-36.0, 26.0, 32.0)
			overview_cam.position = overview_cam.position.lerp(kamikaze.position + off, 0.12)
			var aim_pt := kamikaze.position + (-kamikaze.global_basis.z * 28.0)
			overview_cam.look_at(aim_pt, Vector3.UP)
		else:
			overview_cam.position = Vector3(-48.0, 52.0, 26.0)
			var look_pt := kamikaze.position.lerp(Vector3(0.0, 2.0, -95.0), 0.55)
			overview_cam.look_at(look_pt, Vector3.UP)

	if _hud_label != null and kamikaze != null:
		var imu := kamikaze.get_euler_imu_deg()
		var br_txt := "AI CONNECTED" if (bridge != null and bridge.is_client_connected()) else "MANUAL (WASD+Arrows)"
		var hit_rate := (100.0 * float(total_hits) / float(max(1, total_episodes)))
		_hud_label.text = (
			"[%s] CAM:%s [1/2/3] | F1:Boat F2:Swarm F3:Win F4:Pripyat F5:Port R:Reset | %s | FPS:%d\n" % [
				current_scenario.to_upper(),
				active_cam_mode.to_upper(),
				br_txt,
				Engine.get_frames_per_second(),
			]
			+ "ALT:%4.1fm  SPD:%4.1fm/s  P:%+5.1f  R:%+5.1f  Y:%+6.1f  THR:%2d%%  MIN_D:%5.1fm  HITS:%d/%d (%2.0f%%)" % [
				kamikaze.position.y,
				kamikaze.vel.length(),
				imu.x,
				imu.y,
				imu.z,
				int(round(kamikaze.cmd_throttle * 100.0)),
				min_dist_to_target_m if min_dist_to_target_m < 900.0 else 0.0,
				total_hits,
				total_episodes,
				hit_rate,
			]
		)

	if _hud_result_label != null:
		if episode_done:
			if episode_hit:
				_hud_result_label.text = "DIRECT HIT: %s!" % hit_target_id
				_hud_result_label.add_theme_color_override("font_color", Color(0.25, 1.0, 0.35))
			else:
				_hud_result_label.text = "MISS (%s, min=%.1fm)" % [episode_fail_reason, min_dist_to_target_m]
				_hud_result_label.add_theme_color_override("font_color", Color(1.0, 0.35, 0.25))
		else:
			_hud_result_label.text = ""
