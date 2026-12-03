shader_type spatial;
render_mode cull_disabled;

// Lightweight animated dark Pripyat river water shader for GTX 1650 GL Compatibility.
uniform vec3 deep_color : source_color = vec3(0.05, 0.11, 0.14);
uniform vec3 shallow_color : source_color = vec3(0.11, 0.19, 0.21);
uniform float wave_speed = 0.7;

void fragment() {
	vec2 wp = UV * 140.0;
	float w1 = sin(wp.x * 1.3 + TIME * wave_speed) * cos(wp.y * 1.1 - TIME * wave_speed * 0.8);
	float w2 = sin((wp.x + wp.y) * 2.1 - TIME * wave_speed * 1.3);
	float ripple = (w1 + 0.5 * w2) * 0.33 + 0.5;
	ALBEDO = mix(deep_color, shallow_color, clamp(ripple * 0.65, 0.0, 1.0));
	ROUGHNESS = mix(0.18, 0.38, ripple);
	METALLIC = 0.12;
}
