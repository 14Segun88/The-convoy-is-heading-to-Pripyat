shader_type canvas_item;

// Subtle FLIR thermal scanlines, vignette, and sensor grain for Princess Thermal HUD.
uniform float scanline_strength : hint_range(0.0, 0.25) = 0.06;
uniform float vignette_strength : hint_range(0.0, 0.6) = 0.22;
uniform float time_sec = 0.0;

float hash12(vec2 p) {
	vec3 p3 = fract(vec3(p.xyx) * 0.1031);
	p3 += dot(p3, p3.yzx + 33.33);
	return fract((p3.x + p3.y) * p3.z);
}

void fragment() {
	vec2 uv = UV;
	float scan = sin(uv.y * 360.0 * 3.1415926) * 0.5 + 0.5;
	float grain = (hash12(floor(uv * vec2(320.0, 180.0)) + vec2(fract(time_sec) * 37.0)) - 0.5) * 0.04;
	vec2 d = (uv - vec2(0.5)) * 2.0;
	float vig = clamp(dot(d, d) * vignette_strength, 0.0, 0.45);
	float alpha = clamp(vig + (1.0 - scan) * scanline_strength + abs(grain), 0.0, 0.55);
	COLOR = vec4(0.02, 0.04, 0.05, alpha);
}
