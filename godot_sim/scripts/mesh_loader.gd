class_name MeshLoader
extends RefCounted

## Loads Blender-exported .glb assets either via Godot's imported cache or runtime GLTFDocument.
static func load_glb_scene(res_path: String) -> Node3D:
	if ResourceLoader.exists(res_path):
		var packed: Resource = load(res_path)
		if packed is PackedScene:
			var inst: Node = (packed as PackedScene).instantiate()
			if inst is Node3D:
				return inst as Node3D

	var abs_path := ProjectSettings.globalize_path(res_path)
	if FileAccess.file_exists(abs_path):
		var doc := GLTFDocument.new()
		var state := GLTFState.new()
		var err := doc.append_from_file(abs_path, state)
		if err == OK:
			var scene := doc.generate_scene(state)
			if scene is Node3D:
				return scene
	return null


## Assigns visual layers recursively to all VisualInstance3D descendants.
static func set_layers_recursive(node: Node, mask: int) -> void:
	if node is VisualInstance3D:
		(node as VisualInstance3D).layers = mask
	for child in node.get_children():
		set_layers_recursive(child, mask)


## Creates an unshaded FLIR thermal-layer (Layer 2) clone of all MeshInstance3D nodes under root.
static func build_thermal_proxy(source_root: Node3D, thermal_gray: float) -> Node3D:
	var proxy := Node3D.new()
	proxy.name = "ThermalProxy"
	var g := clampf(thermal_gray, 0.02, 1.0)
	var mat := StandardMaterial3D.new()
	mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	mat.albedo_color = Color(g, g, g, 1.0)
	mat.cull_mode = BaseMaterial3D.CULL_DISABLED
	_clone_meshes_recursive(source_root, source_root, proxy, mat)
	return proxy


static func _clone_meshes_recursive(
	node: Node,
	root: Node3D,
	proxy: Node3D,
	mat: Material
) -> void:
	if node is MeshInstance3D:
		var src := node as MeshInstance3D
		if src.mesh != null:
			var dup := MeshInstance3D.new()
			dup.mesh = src.mesh
			dup.material_override = mat
			dup.layers = 2
			dup.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
			# Compute transform relative to source_root
			var rel := Transform3D.IDENTITY
			var cur: Node = src
			while cur != null and cur != root:
				if cur is Node3D:
					rel = (cur as Node3D).transform * rel
				cur = cur.get_parent()
			dup.transform = rel
			proxy.add_child(dup)
	for child in node.get_children():
		_clone_meshes_recursive(child, root, proxy, mat)
