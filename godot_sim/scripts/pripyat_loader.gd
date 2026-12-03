class_name PripyatCityBuilder
extends RefCounted

## Loads Ruined Pripyat .glb with full Godot 4 trimesh physics collisions, FLIR thermal layer,
## animated Pripyat River water, and 700+ instanced MultiMesh overgrown trees!


static func load_meta() -> Dictionary:
	var path := ProjectSettings.globalize_path("res://assets/maps/pripyat_meta.json")
	if not FileAccess.file_exists(path):
		return {}
	var txt := FileAccess.get_file_as_string(path)
	var parsed = JSON.parse_string(txt)
	if parsed is Dictionary:
		return parsed as Dictionary
	return {}


static func _attach_collisions_recursive(node: Node, stats: Dictionary) -> void:
	if node is MeshInstance3D:
		var mi := node as MeshInstance3D
		if mi.mesh != null:
			# Full Godot 4 trimesh static body collider on every wall, roof, rubble pile, crane & road!
			mi.create_trimesh_collision()
			# Put generated StaticBody3D on collision layer 1
			for child in mi.get_children():
				if child is StaticBody3D:
					(child as StaticBody3D).collision_layer = 1
					(child as StaticBody3D).collision_mask = 1
					stats["colliders"] = int(stats.get("colliders", 0)) + 1
	for child in node.get_children():
		_attach_collisions_recursive(child, stats)


static func _build_instanced_trees(parent: Node3D, tree_positions: Array) -> void:
	var count := tree_positions.size()
	if count <= 0:
		return

	var rng := RandomNumberGenerator.new()
	rng.seed = 198604

	# 1. Trunks MultiMesh (RGB Layer 1)
	var trunk_mesh := CylinderMesh.new()
	trunk_mesh.top_radius = 0.14
	trunk_mesh.bottom_radius = 0.24
	trunk_mesh.height = 4.2
	trunk_mesh.radial_segments = 6
	var trunk_mat := StandardMaterial3D.new()
	trunk_mat.albedo_color = Color(0.24, 0.19, 0.15)
	trunk_mat.roughness = 0.95
	trunk_mesh.material = trunk_mat

	# 2. Weathered autumn/pine foliage MultiMesh (RGB Layer 1 + Thermal Layer 2)
	var crown_mesh := CylinderMesh.new()
	crown_mesh.top_radius = 0.25
	crown_mesh.bottom_radius = 2.6
	crown_mesh.height = 8.4
	crown_mesh.radial_segments = 7
	var crown_mat := StandardMaterial3D.new()
	crown_mat.albedo_color = Color(0.16, 0.24, 0.14)
	crown_mat.roughness = 0.92
	crown_mesh.material = crown_mat

	var crown_mesh_th := CylinderMesh.new()
	crown_mesh_th.top_radius = 0.25
	crown_mesh_th.bottom_radius = 2.6
	crown_mesh_th.height = 8.4
	crown_mesh_th.radial_segments = 7
	var th_mat := StandardMaterial3D.new()
	th_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	th_mat.albedo_color = Color(0.15, 0.15, 0.15, 1.0)
	crown_mesh_th.material = th_mat

	var mm_trunk := MultiMesh.new()
	mm_trunk.transform_format = MultiMesh.TRANSFORM_3D
	mm_trunk.mesh = trunk_mesh
	mm_trunk.instance_count = count

	var mm_crown := MultiMesh.new()
	mm_crown.transform_format = MultiMesh.TRANSFORM_3D
	mm_crown.mesh = crown_mesh
	mm_crown.instance_count = count

	var mm_crown_th := MultiMesh.new()
	mm_crown_th.transform_format = MultiMesh.TRANSFORM_3D
	mm_crown_th.mesh = crown_mesh_th
	mm_crown_th.instance_count = count

	for i in range(count):
		var p = tree_positions[i]
		if not (p is Array) or p.size() < 3:
			continue
		var bx := float(p[0])
		var by := float(p[1])
		var bz := float(p[2])
		var s := rng.randf_range(0.75, 1.55)
		var yaw := rng.randf_range(0.0, TAU)

		var t_basis := Basis(Vector3.UP, yaw).scaled(Vector3(s, s, s))
		mm_trunk.set_instance_transform(i, Transform3D(t_basis, Vector3(bx, by + 2.0 * s, bz)))
		var c_xf := Transform3D(t_basis, Vector3(bx, by + 6.4 * s, bz))
		mm_crown.set_instance_transform(i, c_xf)
		mm_crown_th.set_instance_transform(i, c_xf)

	var mmi_t := MultiMeshInstance3D.new()
	mmi_t.name = "PripyatTreeTrunks"
	mmi_t.multimesh = mm_trunk
	mmi_t.layers = 1
	parent.add_child(mmi_t)

	var mmi_c := MultiMeshInstance3D.new()
	mmi_c.name = "PripyatTreeCrowns"
	mmi_c.multimesh = mm_crown
	mmi_c.layers = 1
	parent.add_child(mmi_c)

	var mmi_ct := MultiMeshInstance3D.new()
	mmi_ct.name = "PripyatTreeCrownsThermal"
	mmi_ct.multimesh = mm_crown_th
	mmi_ct.layers = 2
	mmi_ct.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	parent.add_child(mmi_ct)


static func build_pripyat_root() -> Dictionary:
	"""Load Ruined Pripyat city, attach trimesh collisions, river shader, thermal layer, and trees."""
	var root := Node3D.new()
	root.name = "PripyatCityRoot"

	var meta := load_meta()
	var city_scene := MeshLoader.load_glb_scene("res://assets/maps/pripyat_ruined.glb")
	var col_stats := {"colliders": 0}
	if city_scene != null:
		city_scene.name = "PripyatCityMesh"
		MeshLoader.set_layers_recursive(city_scene, 1)
		root.add_child(city_scene)
		_attach_collisions_recursive(city_scene, col_stats)

		# Thermal Layer 2 clone of the entire ruined city (cool dark concrete 0.20)
		var thermal_city := MeshLoader.build_thermal_proxy(city_scene, 0.20)
		thermal_city.name = "PripyatCityThermal"
		root.add_child(thermal_city)
	else:
		push_warning("PripyatCityBuilder: pripyat_ruined.glb not found!")

	# Pripyat River water surface at y = -0.18m (shows inside carved river basin & eastern bay)
	var water_mesh := PlaneMesh.new()
	water_mesh.size = Vector2(2800.0, 2200.0)
	var water_rgb := MeshInstance3D.new()
	water_rgb.name = "PripyatRiverWater"
	water_rgb.mesh = water_mesh
	water_rgb.position = Vector3(150.0, -0.18, 0.0)
	water_rgb.layers = 1
	var sh: Resource = load("res://shaders/pripyat_water.gdshader")
	if sh is Shader:
		var smat := ShaderMaterial.new()
		smat.shader = sh as Shader
		water_rgb.material_override = smat
	else:
		var wmat := StandardMaterial3D.new()
		wmat.albedo_color = Color(0.06, 0.14, 0.18)
		wmat.roughness = 0.25
		water_rgb.material_override = wmat
	root.add_child(water_rgb)

	var water_th := MeshInstance3D.new()
	water_th.name = "PripyatRiverWaterThermal"
	water_th.mesh = water_mesh
	water_th.position = Vector3(150.0, -0.18, 0.0)
	water_th.layers = 2
	water_th.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	var wtmat := StandardMaterial3D.new()
	wtmat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	wtmat.albedo_color = Color(0.09, 0.09, 0.09, 1.0)
	water_th.material_override = wtmat
	root.add_child(water_th)

	var tree_arr = meta.get("tree_positions", [])
	if tree_arr is Array:
		_build_instanced_trees(root, tree_arr)

	print(
		"[PRIPYAT] City built in Godot 4: colliders=%d, trees=%d" % [
			int(col_stats["colliders"]),
			tree_arr.size() if tree_arr is Array else 0,
		]
	)
	return {"root": root, "meta": meta}
