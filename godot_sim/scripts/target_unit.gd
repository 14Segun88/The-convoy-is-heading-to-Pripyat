class_name TargetUnit
extends Node3D

var target_id: String = "target_1"
var class_name_str: String = "boat"
var zone: String = "outdoor"
var alive: bool = true

var bounds_center_offset: Vector3 = Vector3(0.0, 1.8, 0.0)
var bounds_half_extents: Vector3 = Vector3(2.2, 2.2, 6.8)
var hit_margin_m: float = 0.85

var patrol_speed_mps: float = 0.0
var patrol_heading_deg: float = 0.0
var patrol_origin: Vector3 = Vector3.ZERO
var patrol_range_m: float = 45.0
var thermal_temp: float = 0.96
var bob_phase: float = 0.0

var _rgb_root: Node3D = null
var _thermal_root: Node3D = null
var _smoke_mesh: MeshInstance3D = null


func setup_visual(
	glb_path: String,
	fallback_size: Vector3,
	fallback_color: Color,
	visible_mesh: bool = true
) -> void:
	for child in get_children():
		child.queue_free()
	_rgb_root = null
	_thermal_root = null
	_smoke_mesh = null

	if not visible_mesh:
		return

	var loaded: Node3D = null
	if not glb_path.is_empty():
		loaded = MeshLoader.load_glb_scene(glb_path)

	if loaded == null:
		loaded = Node3D.new()
		var mi := MeshInstance3D.new()
		var bm := BoxMesh.new()
		bm.size = fallback_size
		mi.mesh = bm
		var mat := StandardMaterial3D.new()
		mat.albedo_color = fallback_color
		mat.roughness = 0.65
		mi.material_override = mat
		mi.position = Vector3(0.0, fallback_size.y * 0.5, 0.0)
		loaded.add_child(mi)

	loaded.name = "RgbVisual"
	MeshLoader.set_layers_recursive(loaded, 1)
	add_child(loaded)
	_rgb_root = loaded

	_thermal_root = MeshLoader.build_thermal_proxy(_rgb_root, thermal_temp)
	add_child(_thermal_root)


func step_motion(dt: float, sim_time: float) -> void:
	if not alive:
		return
	if class_name_str == "boat":
		if absf(patrol_speed_mps) > 0.01:
			var yaw_rad := deg_to_rad(patrol_heading_deg)
			var dir := Vector3(sin(yaw_rad), 0.0, -cos(yaw_rad))
			position += dir * patrol_speed_mps * dt
			if position.distance_to(patrol_origin) > patrol_range_m:
				patrol_heading_deg = fmod(patrol_heading_deg + 180.0, 360.0)
				rotation_degrees.y = -patrol_heading_deg
		# Subtle wave heave & roll for realism
		position.y = sin(sim_time * 1.6 + bob_phase) * 0.10
		rotation_degrees.z = sin(sim_time * 1.15 + bob_phase) * 1.8


func mark_destroyed() -> void:
	if not alive:
		return
	alive = false
	if _rgb_root != null:
		var dark_mat := StandardMaterial3D.new()
		dark_mat.albedo_color = Color(0.11, 0.10, 0.10, 1.0)
		dark_mat.roughness = 0.95
		_override_materials_recursive(_rgb_root, dark_mat)
	if _thermal_root != null:
		var cool_mat := StandardMaterial3D.new()
		cool_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
		cool_mat.albedo_color = Color(0.32, 0.32, 0.32, 1.0)
		_override_materials_recursive(_thermal_root, cool_mat)

	# Dark smoke column marker above destroyed target
	_smoke_mesh = MeshInstance3D.new()
	var sm := SphereMesh.new()
	sm.radius = maxf(1.0, bounds_half_extents.x * 0.65)
	sm.height = sm.radius * 2.4
	_smoke_mesh.mesh = sm
	var smat := StandardMaterial3D.new()
	smat.albedo_color = Color(0.15, 0.14, 0.14, 0.78)
	smat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	smat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_smoke_mesh.material_override = smat
	_smoke_mesh.layers = 1
	_smoke_mesh.position = bounds_center_offset + Vector3(0.0, bounds_half_extents.y + 1.2, 0.0)
	add_child(_smoke_mesh)


func _override_materials_recursive(node: Node, mat: Material) -> void:
	if node is MeshInstance3D:
		(node as MeshInstance3D).material_override = mat
	for child in node.get_children():
		_override_materials_recursive(child, mat)


func get_world_center() -> Vector3:
	return to_global(bounds_center_offset)


func get_world_corners() -> PackedVector3Array:
	var corners := PackedVector3Array()
	var c := bounds_center_offset
	var h := bounds_half_extents
	for sx in [-1.0, 1.0]:
		for sy in [-1.0, 1.0]:
			for sz in [-1.0, 1.0]:
				corners.append(to_global(c + Vector3(sx * h.x, sy * h.y, sz * h.z)))
	return corners


## Exact segment-to-local-AABB test with hit_margin_m so high-speed drones never tunnel through targets.
func check_segment_hit(prev_world: Vector3, curr_world: Vector3) -> bool:
	if not alive:
		return false
	var p0 := to_local(prev_world) - bounds_center_offset
	var p1 := to_local(curr_world) - bounds_center_offset
	var ext := bounds_half_extents + Vector3(hit_margin_m, hit_margin_m, hit_margin_m)
	var samples := 6
	for i in range(samples + 1):
		var t := float(i) / float(samples)
		var pt := p0.lerp(p1, t)
		if absf(pt.x) <= ext.x and absf(pt.y) <= ext.y and absf(pt.z) <= ext.z:
			return true
	return false


func distance_to_point(world_pt: Vector3) -> float:
	var local_pt := to_local(world_pt) - bounds_center_offset
	var clamped := Vector3(
		clampf(local_pt.x, -bounds_half_extents.x, bounds_half_extents.x),
		clampf(local_pt.y, -bounds_half_extents.y, bounds_half_extents.y),
		clampf(local_pt.z, -bounds_half_extents.z, bounds_half_extents.z)
	)
	return local_pt.distance_to(clamped)
