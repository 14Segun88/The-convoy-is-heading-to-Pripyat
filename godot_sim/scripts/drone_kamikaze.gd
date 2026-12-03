class_name DroneKamikaze
extends Node3D

## 6-DOF FPV Acro Quadrotor with realistic thrust, drag, angular rates, uptilted camera, and IMU readout.
@export var max_thrust_accel: float = 24.0
@export var gravity_mps2: float = 9.81
@export var quad_drag: float = 0.014
@export var linear_drag: float = 0.16
@export var max_pitch_dps: float = 180.0
@export var max_roll_dps: float = 220.0
@export var max_yaw_dps: float = 160.0
@export var rate_tau_s: float = 0.035
@export var cam_tilt_deg: float = 20.0

var vel: Vector3 = Vector3.ZERO
var ang_vel_dps: Vector3 = Vector3.ZERO  # (pitch_dps, yaw_dps, roll_dps)
var prev_position: Vector3 = Vector3.ZERO

var alive: bool = true
var detonated: bool = false

# Latest normalized controls
var cmd_throttle: float = 0.48
var cmd_pitch_rate: float = 0.0  # +1 nose UP, -1 nose DOWN
var cmd_roll_rate: float = 0.0   # +1 right wing DOWN, -1 left wing DOWN
var cmd_yaw_rate: float = 0.0    # +1 nose RIGHT, -1 nose LEFT

var fpv_viewport: SubViewport = null
var fpv_camera: Camera3D = null
var display_camera: Camera3D = null
var _visual_root: Node3D = null
var _thermal_root: Node3D = null


func _ready() -> void:
	_setup_visuals()
	_setup_cameras()


func _setup_visuals() -> void:
	var loaded := MeshLoader.load_glb_scene("res://assets/models/fpv_kamikaze.glb")
	if loaded == null:
		loaded = Node3D.new()
		var mi := MeshInstance3D.new()
		var bm := BoxMesh.new()
		bm.size = Vector3(0.42, 0.10, 0.42)
		mi.mesh = bm
		var mat := StandardMaterial3D.new()
		mat.albedo_color = Color(0.14, 0.16, 0.18)
		mi.material_override = mat
		loaded.add_child(mi)
	loaded.name = "DroneVisual"
	MeshLoader.set_layers_recursive(loaded, 1)
	add_child(loaded)
	_visual_root = loaded

	_thermal_root = MeshLoader.build_thermal_proxy(_visual_root, 0.85)
	add_child(_thermal_root)


func _setup_cameras() -> void:
	# Offscreen 4:3 RGB SubViewport for Python vision/YOLO capture
	fpv_viewport = SubViewport.new()
	fpv_viewport.name = "FpvSubViewport"
	fpv_viewport.size = Vector2i(640, 480)
	fpv_viewport.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	fpv_viewport.own_world_3d = false
	add_child(fpv_viewport)

	fpv_camera = Camera3D.new()
	fpv_camera.name = "FpvCaptureCam"
	fpv_camera.fov = 78.0
	fpv_camera.near = 0.12
	fpv_camera.far = 900.0
	fpv_camera.cull_mask = 1
	fpv_viewport.add_child(fpv_camera)

	# Direct child display camera for main window view [1]
	display_camera = Camera3D.new()
	display_camera.name = "FpvDisplayCam"
	display_camera.fov = 78.0
	display_camera.near = 0.12
	display_camera.far = 900.0
	display_camera.cull_mask = 1
	display_camera.position = Vector3(0.0, 0.06, -0.18)
	display_camera.rotation_degrees = Vector3(cam_tilt_deg, 0.0, 0.0)
	add_child(display_camera)
	_sync_capture_camera()


func _sync_capture_camera() -> void:
	if fpv_camera != null and display_camera != null:
		fpv_camera.global_transform = display_camera.global_transform


func reset_state(
	spawn_pos: Vector3,
	yaw_deg: float = 0.0,
	init_pitch_deg: float = -16.0,
	init_speed_mps: float = 14.0
) -> void:
	alive = true
	detonated = false
	if _visual_root != null:
		_visual_root.visible = true
	if _thermal_root != null:
		_thermal_root.visible = true

	position = spawn_pos
	prev_position = spawn_pos
	# yaw_deg: 0 = North (-Z), +90 = East (+X); Godot Y rotation is -yaw_deg
	var b := Basis.IDENTITY
	b = b.rotated(Vector3.UP, -deg_to_rad(yaw_deg))
	b = b.rotated(b.x, deg_to_rad(init_pitch_deg))
	global_basis = b.orthonormalized()

	var horiz_fwd := Vector3(sin(deg_to_rad(yaw_deg)), 0.0, -cos(deg_to_rad(yaw_deg)))
	vel = horiz_fwd * init_speed_mps
	ang_vel_dps = Vector3.ZERO
	cmd_throttle = 0.46
	cmd_pitch_rate = 0.0
	cmd_roll_rate = 0.0
	cmd_yaw_rate = 0.0
	_sync_capture_camera()


func set_control(throttle: float, pitch_rate: float, roll_rate: float, yaw_rate: float) -> void:
	cmd_throttle = clampf(throttle, 0.0, 1.0)
	cmd_pitch_rate = clampf(pitch_rate, -1.0, 1.0)
	cmd_roll_rate = clampf(roll_rate, -1.0, 1.0)
	cmd_yaw_rate = clampf(yaw_rate, -1.0, 1.0)


func step_physics(dt: float) -> void:
	if not alive or detonated:
		return
	prev_position = position

	# First-order angular rate dynamics (like Betaflight Acro PID inner loop)
	var target_p := cmd_pitch_rate * max_pitch_dps
	var target_y := cmd_yaw_rate * max_yaw_dps
	var target_r := cmd_roll_rate * max_roll_dps
	var alpha := clampf(dt / maxf(0.005, rate_tau_s), 0.0, 1.0)
	ang_vel_dps.x = lerpf(ang_vel_dps.x, target_p, alpha)
	ang_vel_dps.y = lerpf(ang_vel_dps.y, target_y, alpha)
	ang_vel_dps.z = lerpf(ang_vel_dps.z, target_r, alpha)

	# Apply body-frame rotations:
	# +pitch_dps -> nose UP (+local X)
	# +yaw_dps   -> nose RIGHT (-local Y)
	# +roll_dps  -> right wing DOWN (-local Z)
	var b := global_basis
	b = b.rotated(b.x.normalized(), deg_to_rad(ang_vel_dps.x * dt))
	b = b.rotated(b.y.normalized(), -deg_to_rad(ang_vel_dps.y * dt))
	b = b.rotated(b.z.normalized(), -deg_to_rad(ang_vel_dps.z * dt))
	global_basis = b.orthonormalized()

	# Thrust along drone body +Y + gravity + aerodynamic drag
	var thrust_acc := global_basis.y.normalized() * (cmd_throttle * max_thrust_accel)
	var grav_acc := Vector3(0.0, -gravity_mps2, 0.0)
	var speed := vel.length()
	var drag_acc := -vel * (linear_drag + quad_drag * speed)

	vel += (thrust_acc + grav_acc + drag_acc) * dt
	position += vel * dt
	_sync_capture_camera()


func mark_detonated() -> void:
	detonated = true
	alive = false
	vel = Vector3.ZERO
	ang_vel_dps = Vector3.ZERO
	if _visual_root != null:
		_visual_root.visible = false
	if _thermal_root != null:
		_thermal_root.visible = false


func get_euler_imu_deg() -> Vector3:
	var fwd := -global_basis.z.normalized()
	var rgt := global_basis.x.normalized()
	var upv := global_basis.y.normalized()
	var pitch_deg := rad_to_deg(asin(clampf(fwd.y, -1.0, 1.0)))
	var yaw_deg := rad_to_deg(atan2(fwd.x, -fwd.z))
	var roll_deg := rad_to_deg(atan2(-rgt.y, upv.y))
	return Vector3(pitch_deg, roll_deg, yaw_deg)


func get_telemetry_dict() -> Dictionary:
	var imu := get_euler_imu_deg()
	var fwd := -global_basis.z.normalized()
	return {
		"pos": [snappedf(position.x, 0.001), snappedf(position.y, 0.001), snappedf(position.z, 0.001)],
		"vel": [snappedf(vel.x, 0.001), snappedf(vel.y, 0.001), snappedf(vel.z, 0.001)],
		"fwd": [snappedf(fwd.x, 0.0001), snappedf(fwd.y, 0.0001), snappedf(fwd.z, 0.0001)],
		"rot_deg": [snappedf(imu.x, 0.01), snappedf(imu.y, 0.01), snappedf(imu.z, 0.01)],
		"ang_vel_dps": [snappedf(ang_vel_dps.x, 0.01), snappedf(ang_vel_dps.z, 0.01), snappedf(ang_vel_dps.y, 0.01)],
		"altitude_m": snappedf(position.y, 0.01),
		"airspeed_mps": snappedf(vel.length(), 0.01),
		"cam_tilt_deg": cam_tilt_deg,
		"alive": alive,
		"detonated": detonated,
		"cmd": [
			snappedf(cmd_throttle, 0.001),
			snappedf(cmd_pitch_rate, 0.001),
			snappedf(cmd_roll_rate, 0.001),
			snappedf(cmd_yaw_rate, 0.001),
		],
	}


func capture_jpeg_b64(quality: float = 0.78) -> String:
	if fpv_viewport == null:
		return ""
	var tex := fpv_viewport.get_texture()
	if tex == null:
		return ""
	var img := tex.get_image()
	if img == null or img.is_empty():
		return ""
	var jpg := img.save_jpg_to_buffer(quality)
	return Marshalls.raw_to_base64(jpg)
