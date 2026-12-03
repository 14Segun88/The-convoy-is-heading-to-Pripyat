class_name DronePrincess
extends Node3D

## Stabilized Recon Drone 'Princess' with dedicated FLIR Thermal Camera (Layer 2).
@export var max_speed_mps: float = 16.0
@export var max_yaw_dps: float = 65.0
@export var max_gimbal_dps: float = 45.0

var vel: Vector3 = Vector3.ZERO
var yaw_deg: float = 0.0
var gimbal_pitch_deg: float = -32.0
var alive: bool = true

var cmd_vx: float = 0.0
var cmd_vy: float = 0.0
var cmd_vz: float = 0.0
var cmd_yaw_rate: float = 0.0
var cmd_gimbal_rate: float = 0.0

var thermal_viewport: SubViewport = null
var thermal_camera: Camera3D = null
var display_camera: Camera3D = null
var _gimbal_pivot: Node3D = null


func _ready() -> void:
	_setup_visuals()
	_setup_thermal_camera()


func _setup_visuals() -> void:
	var loaded := MeshLoader.load_glb_scene("res://assets/models/recon_princess.glb")
	if loaded == null:
		loaded = Node3D.new()
		var mi := MeshInstance3D.new()
		var bm := BoxMesh.new()
		bm.size = Vector3(0.85, 0.22, 0.85)
		mi.mesh = bm
		var mat := StandardMaterial3D.new()
		mat.albedo_color = Color(0.82, 0.84, 0.88)
		mi.material_override = mat
		loaded.add_child(mi)
	loaded.name = "PrincessVisual"
	MeshLoader.set_layers_recursive(loaded, 1)
	add_child(loaded)


func _setup_thermal_camera() -> void:
	_gimbal_pivot = Node3D.new()
	_gimbal_pivot.name = "ThermalGimbal"
	_gimbal_pivot.position = Vector3(0.0, -0.18, -0.16)
	add_child(_gimbal_pivot)

	# Dark cold sky environment specifically for FLIR Thermal Camera
	var thermal_env := Environment.new()
	thermal_env.background_mode = Environment.BG_COLOR
	thermal_env.background_color = Color(0.04, 0.04, 0.05, 1.0)
	thermal_env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	thermal_env.ambient_light_color = Color(1.0, 1.0, 1.0, 1.0)
	thermal_env.ambient_light_energy = 1.0

	display_camera = Camera3D.new()
	display_camera.name = "ThermalDisplayCam"
	display_camera.fov = 56.0
	display_camera.near = 0.25
	display_camera.far = 1200.0
	display_camera.cull_mask = 2
	display_camera.environment = thermal_env
	_gimbal_pivot.add_child(display_camera)

	thermal_viewport = SubViewport.new()
	thermal_viewport.name = "ThermalSubViewport"
	thermal_viewport.size = Vector2i(640, 360)
	thermal_viewport.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	thermal_viewport.own_world_3d = false
	add_child(thermal_viewport)

	thermal_camera = Camera3D.new()
	thermal_camera.name = "ThermalCaptureCam"
	thermal_camera.fov = 56.0
	thermal_camera.near = 0.25
	thermal_camera.far = 1200.0
	thermal_camera.cull_mask = 2
	thermal_camera.environment = thermal_env
	thermal_viewport.add_child(thermal_camera)
	_apply_orientation()


func _apply_orientation() -> void:
	rotation_degrees = Vector3(0.0, -yaw_deg, 0.0)
	if _gimbal_pivot != null:
		_gimbal_pivot.rotation_degrees = Vector3(gimbal_pitch_deg, 0.0, 0.0)
	if thermal_camera != null and display_camera != null:
		thermal_camera.global_transform = display_camera.global_transform


func reset_state(spawn_pos: Vector3, init_yaw_deg: float = 0.0, init_gimbal_deg: float = -28.0) -> void:
	alive = true
	position = spawn_pos
	vel = Vector3.ZERO
	yaw_deg = init_yaw_deg
	gimbal_pitch_deg = clampf(init_gimbal_deg, -85.0, 5.0)
	cmd_vx = 0.0
	cmd_vy = 0.0
	cmd_vz = 0.0
	cmd_yaw_rate = 0.0
	cmd_gimbal_rate = 0.0
	_apply_orientation()


func set_control(vx: float, vy: float, vz: float, yaw_rate: float, gimbal_rate: float = 0.0) -> void:
	cmd_vx = clampf(vx, -1.0, 1.0)
	cmd_vy = clampf(vy, -1.0, 1.0)
	cmd_vz = clampf(vz, -1.0, 1.0)
	cmd_yaw_rate = clampf(yaw_rate, -1.0, 1.0)
	cmd_gimbal_rate = clampf(gimbal_rate, -1.0, 1.0)


func step_physics(dt: float) -> void:
	if not alive:
		return
	yaw_deg = fmod(yaw_deg + cmd_yaw_rate * max_yaw_dps * dt + 360.0, 360.0)
	gimbal_pitch_deg = clampf(gimbal_pitch_deg + cmd_gimbal_rate * max_gimbal_dps * dt, -85.0, 5.0)

	var yrad := deg_to_rad(yaw_deg)
	var fwd := Vector3(sin(yrad), 0.0, -cos(yrad))
	var rgt := Vector3(cos(yrad), 0.0, sin(yrad))
	var desired_vel := (fwd * cmd_vz + rgt * cmd_vx + Vector3.UP * cmd_vy) * max_speed_mps
	vel = vel.lerp(desired_vel, clampf(dt * 6.0, 0.0, 1.0))
	position += vel * dt
	position.y = clampf(position.y, 6.0, 180.0)
	_apply_orientation()


func get_telemetry_dict() -> Dictionary:
	return {
		"pos": [snappedf(position.x, 0.001), snappedf(position.y, 0.001), snappedf(position.z, 0.001)],
		"vel": [snappedf(vel.x, 0.001), snappedf(vel.y, 0.001), snappedf(vel.z, 0.001)],
		"yaw_deg": snappedf(yaw_deg, 0.01),
		"gimbal_pitch_deg": snappedf(gimbal_pitch_deg, 0.01),
		"altitude_m": snappedf(position.y, 0.01),
		"alive": alive,
	}


func capture_jpeg_b64(quality: float = 0.80) -> String:
	if thermal_viewport == null:
		return ""
	var tex := thermal_viewport.get_texture()
	if tex == null:
		return ""
	var img := tex.get_image()
	if img == null or img.is_empty():
		return ""
	var jpg := img.save_jpg_to_buffer(quality)
	return Marshalls.raw_to_base64(jpg)
